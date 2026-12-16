from __future__ import annotations

import logging
import hashlib
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from typing import Any
from uuid import UUID, uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, ContextTypes

from app.i18n import reply_localized, translate, translate_markup
from app.security import require_admin
from app.wallet.service import REQUIRED_TOPUP_RECEIVER_NAME

logger = logging.getLogger(__name__)


def _services(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Any]:
    return context.application.bot_data["services"]


def _button(label: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(label, callback_data=data)


async def _retry_unrecorded_check_et_result(
    context: ContextTypes.DEFAULT_TYPE,
    request: dict[str, Any],
) -> bool:
    """Replay Check.et with the same idempotency key if its DB write rolled back."""
    if (
        request.get("status") != "PENDING"
        or request.get("payment_verification_status") != "NOT_CHECKED"
        or request.get("payment_verification_method")
    ):
        return False

    request_id = UUID(str(request["id"]))
    input_type = str(request.get("payment_input_type") or "image").lower()
    input_text = str(request.get("payment_input_text") or "") or None
    file_bytes = None
    file_name = None
    mime_type = None
    receipt_file_id = request.get("payment_receipt_file_id")
    if receipt_file_id:
        telegram_file = await context.bot.get_file(str(receipt_file_id))
        file_bytes = bytes(await telegram_file.download_as_bytearray())
        if input_type == "pdf":
            file_name, mime_type = "receipt.pdf", "application/pdf"
        else:
            file_name, mime_type = "receipt.jpg", "image/jpeg"
    if not file_bytes and not input_text:
        return False

    expected_amount = request.get("payment_expected_amount_etb")
    if expected_amount is None:
        rate = _services(context)["config"].system_coin_topup_rate
        if rate is None:
            return False
        expected_amount = Decimal(str(request["amount"])) * rate

    wallet = _services(context)["wallet"]
    result = await wallet.verify_topup_with_check_et(
        request_id,
        str(request.get("payment_provider") or ""),
        Decimal(str(expected_amount)),
        input_type,
        input_text=input_text,
        file_bytes=file_bytes,
        file_name=file_name,
        mime_type=mime_type,
    )
    if result.get("status") != "APPROVED":
        return True

    try:
        referrals = _services(context)["referrals"]
        await referrals.process_coin_topup_commission_jobs()
        await referrals.notify_coin_topup_commission(request_id)
    except Exception as exc:
        logger.info("Top-up referral commission processing was deferred", extra={"error_type": type(exc).__name__})
    try:
        await context.bot.send_message(
            chat_id=int(request["telegram_user_id"]),
            text=(
                f"Your {Decimal(str(request['amount'])):.2f} system coins were added. "
                f"New balance: {Decimal(str(result.get('balance') or 0)):.2f} coins."
            ),
        )
    except TelegramError as exc:
        logger.info("Customer could not be notified about recovered Check.et credit", extra={"error_type": type(exc).__name__})
    return True


async def _show(update: Update, text: str, keyboard: InlineKeyboardMarkup | None = None) -> None:
    user_id = update.effective_user.id if update.effective_user else None
    text = translate(text, user_id)
    keyboard = translate_markup(keyboard, user_id)
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text, reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True,
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text, reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True,
        )


def _wallet_keyboard(demo_mode: bool = False) -> InlineKeyboardMarkup:
    rows = [] if demo_mode else [[_button("➕ Top Up Coins", "wallet:topup")]]
    rows.append([_button("🏠 Main Dashboard", "user:main")])
    return InlineKeyboardMarkup(rows)


def _provider_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("🏦 CBE", "wallet:provider:cbe"), _button("📱 Telebirr", "wallet:provider:telebirr")],
        [_button("Cancel", "wallet:cancel")],
    ])


def _promo_choice_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("🎟 Enter promo code", "wallet:promo:enter"), _button("Continue without code", "wallet:promo:skip")],
        [_button("Cancel", "wallet:cancel")],
    ])


async def start_topup_package(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    amount: int,
    promo_code: str = "",
) -> None:
    """Resume a package chosen in the user Mini App inside the safe receipt chat flow."""
    user = update.effective_user
    if not user or amount not in {50, 100, 200, 500, 1000, 3000}:
        return
    service = _services(context)["wallet"]
    action: dict[str, Any] = {
        "kind": "topup_promo",
        "amount": str(amount),
        "idempotency_key": str(uuid4()),
    }
    if context.application.bot_data["services"]["config"].demo_mode:
        await _show(update, "Coin top-ups are unavailable in this demo.", _wallet_keyboard(demo_mode=True))
        return
    if promo_code:
        promo = await service.active_discount_code(promo_code)
        if not promo:
            await _show(
                update,
                f"The promotion code was no longer active. You can continue with {amount:,} coins without it, or return to your wallet.",
                InlineKeyboardMarkup([
                    [_button("Continue without code", "wallet:promo:skip")],
                    [_button("Open Wallet", "wallet:home")],
                ]),
            )
            context.user_data["wallet_pending"] = action
            return
        action.update({
            "kind": "topup_provider",
            "promo_code": str(promo.get("promo_code") or ""),
            "discount_percent": str(promo.get("discount_percent") or 0),
        })
        context.user_data["wallet_pending"] = action
        await _show(
            update,
            f"<b>{amount:,} system coins</b> · promo <code>{promo['promo_code']}</code> applied ({Decimal(str(promo['discount_percent'])):.2f}% off). Choose where you will pay:",
            _provider_keyboard(),
        )
        return
    context.user_data["wallet_pending"] = action
    await _show(
        update,
        f"<b>{amount:,} system coins</b>. Would you like to apply a promotion code before choosing a payment method?",
        _promo_choice_keyboard(),
    )


def _promo_retry_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("Continue without code", "wallet:promo:skip")],
        [_button("Cancel", "wallet:cancel")],
    ])


def _topup_package_keyboard() -> InlineKeyboardMarkup:
    packages = (50, 100, 200, 500, 1000, 3000)
    rows = [
        [_button(f"{amount:,} coins", f"wallet:package:{amount}") for amount in packages[index:index + 2]]
        for index in range(0, len(packages), 2)
    ]
    rows.extend([
        [_button("Other amount", "wallet:other")],
        [_button("Cancel", "wallet:cancel")],
    ])
    return InlineKeyboardMarkup(rows)


def _receipt_input_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("Cancel", "wallet:cancel")]])


def _display_datetime(value: Any) -> str:
    return escape(str(value or "Not provided by provider")[:80])


async def show_user_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    service = _services(context)["wallet"]
    topups_page = max(0, int(context.user_data.get("wallet_topups_page", 0)))
    activity_page = max(0, int(context.user_data.get("wallet_activity_page", 0)))
    page_size = 5
    try:
        balance = await service.balance(user.id)
        requests_page = await service.requests_for_user(user.id, topups_page, page_size)
        ledger_page = await service.ledger_for_user(user.id, activity_page, page_size)
    except Exception as exc:
        logger.warning("System coin wallet is unavailable", extra={"error_type": type(exc).__name__})
        await _show(
            update,
            "<b>💼 Wallet</b>\nYour wallet is temporarily unavailable. Please try again shortly or contact support if this continues.",
            InlineKeyboardMarkup([[_button("Main Dashboard", "user:main")]]),
        )
        return

    demo_mode = _services(context)["config"].demo_mode
    requests = requests_page[:page_size]
    ledger = ledger_page[:page_size]
    lines = [
        "<b>💼 SYSTEM COIN WALLET</b>",
        "<i>Your balance, top-ups, and account activity</i>",
        "",
        "<b>🪙 AVAILABLE BALANCE</b>",
        f"<b>{balance:,.2f} coins</b>",
    ]
    if demo_mode:
        lines.append("\n<i>Top-ups are paused in this demo.</i>")
    if requests:
        lines.extend(["", f"<b>🧾 TOP-UPS · PAGE {topups_page + 1}</b>"])
        for request in requests:
            raw_status = str(request.get("status") or "PENDING").upper()
            status = {
                "PENDING": "Processing",
                "APPROVED": "Coins added",
                "REJECTED": "Not approved",
                "EXPIRED": "Expired",
            }.get(raw_status, raw_status.replace("_", " ").title())
            date = str(request.get("created_at") or "")[:10]
            status_icon = "🟡" if raw_status == "PENDING" else "✅" if raw_status == "APPROVED" else "⚪"
            lines.append(f"{status_icon} <b>{Decimal(str(request.get('amount') or 0)):,.2f} coins</b> · {escape(status)} · {escape(date)}")
            if request.get("coin_discount_code"):
                lines.append(f"  Promo {escape(str(request['coin_discount_code']))} · {Decimal(str(request.get('coin_discount_percent') or 0)):.2f}% off · paid {Decimal(str(request.get('payment_expected_amount_etb') or 0)):.2f} ETB")
    if ledger:
        lines.extend(["", f"<b>📜 ACCOUNT ACTIVITY · PAGE {activity_page + 1}</b>"])
        for entry in ledger:
            label = str(entry.get("entry_type") or "ACTIVITY").replace("_", " ").title()
            date = str(entry.get("created_at") or "")[:10]
            lines.append(f"🔹 {escape(label)} · <b>{Decimal(str(entry.get('amount') or 0)):+,.2f}</b> · {escape(date)}")
    if not requests and not ledger:
        lines.extend(["", "<i>No wallet activity yet. Your transactions will appear here.</i>"])

    rows = list(_wallet_keyboard(demo_mode).inline_keyboard)
    if topups_page or len(requests_page) > page_size:
        navigation: list[InlineKeyboardButton] = []
        if topups_page:
            navigation.append(_button("‹ Top-ups", f"wallet:page:topups:{topups_page - 1}"))
        if len(requests_page) > page_size:
            navigation.append(_button("Top-ups ›", f"wallet:page:topups:{topups_page + 1}"))
        rows.insert(-1, navigation)
    if activity_page or len(ledger_page) > page_size:
        navigation = []
        if activity_page:
            navigation.append(_button("‹ Activity", f"wallet:page:activity:{activity_page - 1}"))
        if len(ledger_page) > page_size:
            navigation.append(_button("Activity ›", f"wallet:page:activity:{activity_page + 1}"))
        rows.insert(-1, navigation)
    await _show(update, "\n".join(lines), InlineKeyboardMarkup(rows))


async def wallet_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = update.effective_user
    if not query or not user:
        return
    if not update.effective_chat or update.effective_chat.type != "private":
        await query.answer(translate("Open the bot in a private chat to use your wallet.", user.id), show_alert=True)
        return
    context.user_data.pop("customer_dashboard_pending", None)
    data = query.data or ""
    project_pending = context.user_data.get("academic_project_pending")
    if isinstance(project_pending, dict) and project_pending.get("kind") == "project_payment_receipt":
        context.user_data.pop("academic_project_pending", None)
    is_topup_action = (
        data in {"wallet:topup", "wallet:other"}
        or data.startswith("wallet:package:")
        or data.startswith("wallet:provider:")
        or data.startswith("wallet:promo:")
    )
    if is_topup_action and _services(context)["config"].demo_mode:
        context.user_data.pop("wallet_pending", None)
        await query.answer("Coin top-ups are disabled in this free demo.", show_alert=True)
        await show_user_wallet(update, context)
        return
    await query.answer()
    if data == "wallet:home":
        context.user_data.pop("wallet_pending", None)
        context.user_data.pop("wallet_topups_page", None)
        context.user_data.pop("wallet_activity_page", None)
        await show_user_wallet(update, context)
    elif data.startswith("wallet:page:topups:") or data.startswith("wallet:page:activity:"):
        _, _, kind, raw_page = data.split(":", 3)
        try:
            page = max(0, min(int(raw_page), 10_000))
        except ValueError:
            page = 0
        context.user_data[f"wallet_{kind}_page"] = page
        await show_user_wallet(update, context)
    elif data == "wallet:topup":
        context.user_data["wallet_pending"] = {"kind": "topup_package"}
        await _show(
            update,
            "<b>Top up your system coins</b>\nChoose a package, make the payment, then send your receipt or payment message here. We’ll review it and let you know when your coins are added.",
            _topup_package_keyboard(),
        )
    elif data == "wallet:other":
        action = context.user_data.get("wallet_pending")
        if not isinstance(action, dict) or action.get("kind") != "topup_package":
            await show_user_wallet(update, context)
            return
        context.user_data["wallet_pending"] = {"kind": "topup_amount"}
        await _show(
            update,
            "Send the number of coins you want to purchase. You can use up to two decimal places.",
            _receipt_input_keyboard(),
        )
    elif data.startswith("wallet:package:"):
        action = context.user_data.get("wallet_pending")
        try:
            amount = int(data.rsplit(":", 1)[1])
        except (ValueError, IndexError):
            amount = 0
        if not isinstance(action, dict) or action.get("kind") != "topup_package" or amount not in {50, 100, 200, 500, 1000, 3000}:
            context.user_data.pop("wallet_pending", None)
            await _show(update, "That coin package expired. Open Wallet and choose a package again.", _wallet_keyboard())
            return
        context.user_data["wallet_pending"] = {
            "kind": "topup_promo", "amount": str(amount), "idempotency_key": str(uuid4()),
        }
        prompt = f"{translate('Selected coin package:', user.id)} <b>{amount:,} {translate('system coins', user.id)}</b>. {translate('Have a promo code?', user.id)}"
        await _show(update, prompt, _promo_choice_keyboard())
    elif data == "wallet:promo:enter":
        action = context.user_data.get("wallet_pending")
        if not isinstance(action, dict) or action.get("kind") != "topup_promo":
            await show_user_wallet(update, context)
            return
        action["kind"] = "topup_promo_code"
        context.user_data["wallet_pending"] = action
        await _show(update, "Send your promo code exactly as shown.", _promo_retry_keyboard())
    elif data == "wallet:promo:skip":
        action = context.user_data.get("wallet_pending")
        if not isinstance(action, dict) or action.get("kind") not in {"topup_promo", "topup_promo_code"}:
            await show_user_wallet(update, context)
            return
        action.pop("promo_code", None)
        action.pop("discount_percent", None)
        action["kind"] = "topup_provider"
        context.user_data["wallet_pending"] = action
        await _show(update, "Choose where you will pay:", _provider_keyboard())
    elif data.startswith("wallet:provider:"):
        provider = data.rsplit(":", 1)[1]
        if provider not in {"cbe", "telebirr"}:
            await show_user_wallet(update, context)
            return
        action = context.user_data.get("wallet_pending")
        if not isinstance(action, dict) or action.get("kind") != "topup_provider":
            await show_user_wallet(update, context)
            return
        action.update({"kind": "topup_receipt", "provider": provider})
        context.user_data["wallet_pending"] = action
        config = _services(context)["config"]
        provider_name = "CBE" if provider == "cbe" else "Telebirr"
        rate = config.system_coin_topup_rate
        base_amount = (Decimal(action["amount"]) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if rate is not None else None
        discount_percent = Decimal(str(action.get("discount_percent") or 0))
        payment_amount = (base_amount * (Decimal("100") - discount_percent) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if base_amount is not None else None
        lines = [f"<b>{provider_name} payment receipt</b>"]
        if payment_amount is not None:
            if discount_percent:
                lines.append(f"Package: {base_amount:.2f} ETB · discount: {discount_percent:.2f}% · pay <b>{payment_amount:.2f} ETB</b> for {Decimal(action['amount']):.2f} coins.")
                lines.append(f"Promo code: <code>{escape(str(action.get('promo_code') or ''))}</code>")
            else:
                lines.append(f"Pay <b>{payment_amount:.2f} ETB</b> for {Decimal(action['amount']):.2f} coins.")
        else:
            lines.append(f"Request: {Decimal(action['amount']):.2f} coins. The coin price is not configured yet, so an administrator will review the amount.")
        receiving_account = (
            config.system_coin_topup_receiver_account.strip()
            if provider == "cbe"
            else config.system_coin_topup_telebirr_receiver_account.strip()
        )
        account_label = "CBE account number" if provider == "cbe" else "Telebirr account / phone"
        if receiving_account:
            lines.append(f"👤 Receiver: <b>{escape(REQUIRED_TOPUP_RECEIVER_NAME)}</b>\n🏦 {account_label}: <code>{escape(receiving_account)}</code>")
        else:
            lines.append(f"⚠️ The {provider_name} receiving account is not configured. Please contact support before paying.")
        if config.system_coin_topup_payment_instructions.strip():
            lines.append(escape(config.system_coin_topup_payment_instructions.strip()[:700]))
        lines.append("Send a receipt photo or PDF, paste the payment SMS or transaction reference, or send the bank receipt link. We’ll check the payment and update your wallet.")
        await _show(update, "\n\n".join(lines), _receipt_input_keyboard())
    elif data == "wallet:cancel":
        context.user_data.pop("wallet_pending", None)
        await show_user_wallet(update, context)


async def wallet_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    action = context.user_data.get("wallet_pending")
    message = update.effective_message
    user = update.effective_user
    if not isinstance(action, dict) or not message or not user:
        return False
    if _services(context)["config"].demo_mode:
        context.user_data.pop("wallet_pending", None)
        await reply_localized(message, "Coin top-ups are disabled in this free personal demo.", user.id)
        return True
    if not update.effective_chat or update.effective_chat.type != "private":
        return False
    value = (message.text or message.caption or "").strip()

    if action.get("kind") == "topup_amount":
        try:
            amount = Decimal(value)
        except InvalidOperation:
            await reply_localized(message, "Send a valid coin amount, such as 100 or 250.50.", user.id)
            return True
        if not amount.is_finite() or amount <= 0 or amount > Decimal("1000000000") or amount.as_tuple().exponent < -2:
            await reply_localized(message, "Amount must be greater than zero, at most 1,000,000,000 coins, and use no more than two decimal places.", user.id)
            return True
        context.user_data["wallet_pending"] = {
            "kind": "topup_promo", "amount": str(amount), "idempotency_key": str(uuid4()),
        }
        await reply_localized(message, "Have a promo code?", user.id, reply_markup=_promo_choice_keyboard())
        return True

    if action.get("kind") == "topup_promo_code":
        if not value or len(value) > 40:
            await reply_localized(message, "Send a valid promo code, or continue without one.", user.id, reply_markup=_promo_retry_keyboard())
            return True
        try:
            promo = await _services(context)["wallet"].active_discount_code(value)
        except Exception as exc:
            logger.warning("Coin promo code could not be checked", extra={"error_type": type(exc).__name__})
            await reply_localized(message, "Promo codes are temporarily unavailable. Please try again shortly.", user.id, reply_markup=_promo_retry_keyboard())
            return True
        if not promo:
            await reply_localized(message, "That promo code is invalid or its discount session has ended. Try another code or continue without one.", user.id, reply_markup=_promo_retry_keyboard())
            return True
        action.update({
            "kind": "topup_provider",
            "promo_code": promo["promo_code"],
            "discount_percent": str(promo["discount_percent"]),
        })
        context.user_data["wallet_pending"] = action
        prompt = (
            f"{translate('Promo applied:', user.id)} {Decimal(str(promo['discount_percent'])):.2f}% "
            f"{translate('off. Choose where you will pay:', user.id)}"
        )
        await reply_localized(message, prompt, user.id, reply_markup=_provider_keyboard())
        return True

    if action.get("kind") == "topup_receipt":
        file_id, file_size, mime_type, attachment_kind = _receipt_attachment(message)
        evidence_text = (message.text or message.caption or "").strip()
        if not file_id and not evidence_text:
            await reply_localized(message, "Send a receipt photo or PDF, paste the payment SMS or reference, or send a receipt link.", user.id)
            return True
        if file_id and attachment_kind not in {"image", "pdf"}:
            await reply_localized(message, "For payment evidence, send a receipt photo, a PDF, the SMS text, a transaction reference, or a bank receipt link.", user.id)
            return True
        if file_size and file_size > 10 * 1024 * 1024:
            await reply_localized(message, "The receipt file is over 10 MB. Send a smaller file or paste the SMS/reference text.", user.id)
            return True
        file_bytes: bytes | None = None
        try:
            if file_id:
                telegram_file = await context.bot.get_file(file_id)
                file_bytes = bytes(await telegram_file.download_as_bytearray())
        except Exception as exc:
            logger.info("Top-up receipt file could not be downloaded", extra={"error_type": type(exc).__name__})
            await reply_localized(message, "I couldn't read that receipt file. Please send it again or paste the payment SMS/reference.", user.id)
            return True
        if file_bytes is not None and (not file_bytes or len(file_bytes) > 10 * 1024 * 1024):
            await reply_localized(message, "The receipt file must be smaller than 10 MB. Send a smaller file.", user.id)
            return True
        if evidence_text and len(evidence_text) > 50_000:
            await reply_localized(message, "Receipt text is too long. Send the payment SMS or reference in a shorter message.", user.id)
            return True
        provider = str(action.get("provider") or "")
        if file_bytes is not None:
            input_fingerprint = hashlib.sha256(file_bytes).hexdigest()
            receipt_fingerprint = input_fingerprint if attachment_kind == "image" else None
            input_type = attachment_kind or "image"
            transaction_id = f"{input_type.upper()}-{input_fingerprint[:32].upper()}"
            extension = {
                "application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png",
                "image/webp": "webp", "image/gif": "gif",
            }.get(mime_type or "", "jpg")
            file_name = f"receipt.{extension}"
        else:
            normalized_text = re.sub(r"\s+", " ", evidence_text).strip()
            input_fingerprint = hashlib.sha256(f"{provider}\x1f{normalized_text}".encode("utf-8")).hexdigest()
            receipt_fingerprint = None
            check_url = _services(context)["wallet"]._check_et_receipt_url(evidence_text)
            input_type = "url" if check_url else "text"
            transaction_id = f"{input_type.upper()}-{input_fingerprint[:32].upper()}"
            file_name = None
            mime_type = None
        config = _services(context)["config"]
        storage_channel = config.project_storage_channel_id.strip()
        if not storage_channel:
            await reply_localized(message, "Payment receipt storage is not configured. Please contact support before retrying.", user.id,
                reply_markup=_receipt_input_keyboard())
            return True
        channel_chat = None
        copied = None
        try:
            storage_chat: int | str = int(storage_channel) if storage_channel.lstrip("-").isdigit() else storage_channel
            channel_chat = await context.bot.get_chat(storage_chat)
            if str(channel_chat.type) != "channel" or channel_chat.username:
                await reply_localized(message, "The configured payment receipt destination must be a private Telegram channel. Please contact support.", user.id,
                    reply_markup=_receipt_input_keyboard())
                return True
            stored_header = (
                f"SYSTEM COIN TOP-UP {input_type.upper()}\nTELEGRAM USER: {user.id}\nPROVIDER: {provider.upper()}\n"
                f"COINS REQUESTED: {Decimal(action['amount']):.2f}\nPROMO CODE: {action.get('promo_code') or 'none'}"
            )
            if file_id:
                stored_caption = stored_header
                if evidence_text:
                    stored_caption += "\n\n" + evidence_text[:600]
                copied = await context.bot.copy_message(
                    chat_id=channel_chat.id, from_chat_id=message.chat_id, message_id=message.message_id,
                    caption=stored_caption[:1024],
                )
            else:
                stored_text = f"{stored_header}\n\n{evidence_text}"
                copied = await context.bot.send_message(
                    chat_id=channel_chat.id, text=stored_text[:4000], disable_web_page_preview=True,
                )
        except TelegramError as exc:
            logger.info("Top-up receipt could not be stored in the private payment channel", extra={"error_type": type(exc).__name__})
            await reply_localized(message, "Telegram could not store this receipt in the private payment channel. Please retry shortly.", user.id,
                reply_markup=_receipt_input_keyboard())
            return True
        payment_details = f"{input_type.upper()} payment evidence submitted for review."
        amount = Decimal(action["amount"])
        wallet = _services(context)["wallet"]
        try:
            request = await wallet.create_topup_request(
                user.id, amount, provider, transaction_id, payment_details,
                file_id, receipt_fingerprint, UUID(action["idempotency_key"]),
                int(channel_chat.id), int(copied.message_id), action.get("promo_code"),
                input_type=input_type,
                input_text=evidence_text or None,
                input_fingerprint=input_fingerprint,
            )
        except Exception as exc:
            logger.warning("System coin top-up request failed", extra={"error_type": type(exc).__name__})
            try:
                await context.bot.delete_message(chat_id=channel_chat.id, message_id=copied.message_id)
            except TelegramError:
                pass
            failure = (
                "I couldn't save this receipt. The discount session may have ended while you were preparing payment. Please check the promo code and start the top-up again."
                if action.get("promo_code") else
                "I couldn't save this receipt. Please try again from Wallet; your receipt has not been credited."
            )
            await reply_localized(message, failure, user.id)
            return True
        if request.get("duplicate"):
            try:
                await context.bot.delete_message(chat_id=channel_chat.id, message_id=copied.message_id)
            except TelegramError:
                pass
            context.user_data.pop("wallet_pending", None)
            await reply_localized(message,
                "This exact receipt or message has already been submitted for a payment. Each payment input can be used only once.",
                user.id,
                reply_markup=_wallet_keyboard(),
            )
            return True
        status = str(request.get("status") or "PENDING")
        saved_channel_id = request.get("storage_channel_id")
        saved_message_id = request.get("storage_message_id")
        if status != "PENDING":
            try:
                await context.bot.delete_message(chat_id=channel_chat.id, message_id=copied.message_id)
            except TelegramError:
                pass
            context.user_data.pop("wallet_pending", None)
            await reply_localized(message, f"This receipt has already been processed. Current status: {status.title()}.", user.id, reply_markup=_wallet_keyboard())
            return True
        if str(saved_channel_id or "") != str(channel_chat.id) or str(saved_message_id or "") != str(copied.message_id):
            try:
                await context.bot.delete_message(chat_id=channel_chat.id, message_id=copied.message_id)
            except TelegramError:
                pass
            context.user_data.pop("wallet_pending", None)
            await reply_localized(message, "This top-up request is already waiting for admin review.", user.id,
                reply_markup=_wallet_keyboard())
            return True
        context.user_data.pop("wallet_pending", None)
        request_id = str(request["id"])
        expected_etb = Decimal(str(request.get("payment_expected_amount_etb") or 0))
        promo_code = request.get("coin_discount_code")
        discount_percent = Decimal(str(request.get("coin_discount_percent") or 0))
        discount_note = f" Promo {promo_code} applied ({discount_percent:.2f}% off)." if promo_code else ""
        try:
            verification = await wallet.verify_topup_with_check_et(
                UUID(request_id), provider, expected_etb, input_type,
                input_text=evidence_text or None,
                file_bytes=file_bytes,
                file_name=file_name,
                mime_type=mime_type,
            )
        except Exception as exc:
            logger.warning("Check.et top-up verification failed safely", extra={"error_type": type(exc).__name__})
            verification = {"status": "PENDING", "verification_status": "MANUAL_REVIEW",
                            "verification_details": "Automatic verification could not complete. Admin review is required."}

        username = f"@{user.username}" if user.username else "not set"
        provider_name = "CBE" if provider == "cbe" else "Telebirr"
        base_etb = Decimal(str(request.get("payment_base_amount_etb") or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if verification.get("status") == "APPROVED":
            balance = Decimal(str(verification.get("balance") or 0))
            try:
                referrals = _services(context)["referrals"]
                await referrals.process_coin_topup_commission_jobs()
                await referrals.notify_coin_topup_commission(request_id)
            except Exception as exc:
                logger.info("Coin top-up referral notification could not be sent", extra={"error_type": type(exc).__name__})
            await reply_localized(
                message,
                f"✅ Payment confirmed. {amount:.2f} coins were added to your wallet. New balance: {balance:.2f} coins.{discount_note}",
                user.id,
                reply_markup=_wallet_keyboard(),
            )
            notice = (
                f"✅ SYSTEM COIN TOP-UP AUTO-VERIFIED\nRequest: {request_id}\nCustomer: {user.full_name} ({username})\n"
                f"Telegram user ID: {user.id}\nCredited: {amount:.2f} coins\nProvider: {provider_name}\n"
                f"Paid: {verification.get('payment_amount_etb', 'verified')} ETB\nReference: {verification.get('payment_transaction_id', transaction_id)}"
            )
        else:
            verification_note = str(verification.get("verification_details") or "Payment requires a closer review.")
            await reply_localized(
                message,
                f"🕓 Thanks, your payment details have been received for {amount:.2f} coins.{discount_note} Our team is checking them now. We’ll message you when your wallet is updated.",
                user.id,
                reply_markup=_wallet_keyboard(),
            )
            notice = (
                f"🕓 SYSTEM COIN TOP-UP · ADMIN REVIEW\nRequest: {request_id}\nCustomer: {user.full_name} ({username})\n"
                f"Telegram user ID: {user.id}\nRequested: {amount:.2f} coins\nProvider: {provider_name}\n"
                f"Input: {input_type.upper()} · {transaction_id}\nPackage price: {base_etb:.2f} ETB\n"
                + (f"Promo: {promo_code} ({discount_percent:.2f}% off)\n" if promo_code else "")
                + f"Minimum payment due: {expected_etb:.2f} ETB\nCheck.et: {verification_note}"
            )
        keyboard = InlineKeyboardMarkup([[_button("Open Top-Up", f"walletadmin:review:{request_id}")]])
        for admin_id in config.admin_ids:
            try:
                await context.bot.send_message(
                    chat_id=admin_id, text=notice,
                    reply_markup=keyboard, disable_web_page_preview=True,
                )
            except TelegramError as exc:
                logger.info("Top-up request notification could not be delivered", extra={"error_type": type(exc).__name__})
        return True
    return False


def _receipt_attachment(message: Any) -> tuple[str | None, int | None, str | None, str | None]:
    if getattr(message, "photo", None):
        photo = message.photo[-1]
        return photo.file_id, photo.file_size, "image/jpeg", "image"
    document = getattr(message, "document", None)
    if not document:
        return None, None, None, None
    mime_type = str(getattr(document, "mime_type", "") or "").lower()
    if mime_type.startswith("image/"):
        return document.file_id, document.file_size, mime_type, "image"
    if mime_type == "application/pdf" or str(getattr(document, "file_name", "")).lower().endswith(".pdf"):
        return document.file_id, document.file_size, "application/pdf", "pdf"
    return None, document.file_size, mime_type, None


async def wallet_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, _services(context)["config"].admin_ids):
        return
    query = update.callback_query
    if not query:
        return
    if not update.effective_chat or update.effective_chat.type != "private":
        await query.answer("Open the admin dashboard in a private chat.", show_alert=True)
        return
    if _services(context)["config"].demo_mode:
        await query.answer("Top-up approvals are disabled in this free personal demo.", show_alert=True)
        await _show(update, "System coin top-ups and approvals are disabled in this free personal demo.",
                    InlineKeyboardMarkup([[_button("Admin Dashboard", "mkt:main")]]))
        return
    await query.answer()
    data = query.data or ""
    if data not in {"walletadmin:discount_create", "walletadmin:discount_cancel"}:
        context.user_data.pop("wallet_admin_discount_pending", None)
    service = _services(context)["wallet"]
    try:
        if data == "walletadmin:home" or data.startswith("walletadmin:home:"):
            try:
                page = int(data.rsplit(":", 1)[1]) if data != "walletadmin:home" else 0
            except ValueError:
                page = 0
            page = max(0, page)
            page_size = 20
            request_page = await service.pending_requests(page, page_size)
            requests = request_page[:page_size]
            rows = [[_button(f"Review {Decimal(str(row['amount'])):.2f} · user {row['telegram_user_id']}", f"walletadmin:review:{row['id']}")] for row in requests]
            if not requests:
                rows.append([_button("🔄 Refresh Queue", f"walletadmin:home:{page}")])
                text = f"<b>🪙 SYSTEM COIN TOP-UPS · PAGE {page + 1}</b>\n\n✅ No pending receipt reviews."
            else:
                text = f"<b>🪙 SYSTEM COIN TOP-UPS · PAGE {page + 1}</b>\n\n🕓 <b>{len(requests)} receipt(s)</b> shown. Open a request to inspect its receipt before approving."
            navigation: list[InlineKeyboardButton] = []
            if page > 0:
                navigation.append(_button("‹ Previous", f"walletadmin:home:{page - 1}"))
            if len(request_page) > page_size:
                navigation.append(_button("Next ›", f"walletadmin:home:{page + 1}"))
            if navigation:
                rows.append(navigation)
            rows.append([_button("🎟 Coin Discounts", "walletadmin:discounts")])
            rows.append([_button("👑 Admin Dashboard", "mkt:main")])
            await _show(update, text, InlineKeyboardMarkup(rows))
        elif data == "walletadmin:discounts" or data.startswith("walletadmin:discounts:"):
            try:
                page = int(data.rsplit(":", 1)[1]) if data != "walletadmin:discounts" else 0
            except ValueError:
                page = 0
            await show_discount_sessions(update, context, max(0, page))
        elif data == "walletadmin:discount_create":
            context.user_data["wallet_admin_discount_pending"] = {"stage": "percentage"}
            await _show(
                update,
                "<b>Create coin discount</b>\nSend the discount percentage, from 0.01 to 99.99. I’ll create one promo code and one AI promotion draft.",
                _discount_cancel_keyboard(),
            )
        elif data == "walletadmin:discount_cancel":
            context.user_data.pop("wallet_admin_discount_pending", None)
            await show_discount_sessions(update, context, 0)
        elif data.startswith("walletadmin:discount_end:"):
            session_id = UUID(data.rsplit(":", 1)[1])
            ended = await service.end_discount_session(session_id, update.effective_user.id)
            try:
                await _services(context)["settings"].audit(
                    update.effective_user.id, "coin_discount_session_ended", "coin_discount_session", str(session_id),
                )
            except Exception as audit_error:
                logger.warning("Coin discount session end audit event could not be saved (%s)", type(audit_error).__name__)
            await show_discount_sessions(update, context, 0, notice=f"Ended promo code {escape(str(ended['promo_code']))}.")
        elif data.startswith("walletadmin:review:"):
            request_id = UUID(data.split(":", 2)[2])
            request = await service.topup_request(request_id)
            if not request:
                raise ValueError("Top-up request not found.")
            if request.get("payment_verification_status") == "NOT_CHECKED":
                try:
                    await _retry_unrecorded_check_et_result(context, request)
                    request = await service.topup_request(request_id) or request
                except Exception as exc:
                    logger.warning("Check.et result replay failed", extra={"error_type": type(exc).__name__})
            status = str(request.get("status") or "UNKNOWN")
            amount = Decimal(str(request.get("amount") or 0))
            provider = str(request.get("payment_provider") or "Not provided").upper()
            transaction_id = str(request.get("payment_transaction_id") or "Not provided")
            rate = _services(context)["config"].system_coin_topup_rate
            expected_etb_amount = request.get("payment_expected_amount_etb")
            if expected_etb_amount is None and rate is not None:
                expected_etb_amount = (amount * rate).quantize(Decimal("0.01"))
            text = (
                "<b>Review System Coin Top-Up</b>\n"
                f"Request: <code>{request_id}</code>\nCustomer Telegram ID: <code>{request['telegram_user_id']}</code>\n"
                f"Amount: <b>{amount:.2f} coins</b>\nStatus: {escape(status)}\nProvider: {escape(provider)}\n"
                f"Input: <b>{escape(str(request.get('payment_input_type') or 'image').upper())}</b> · <code>{escape(transaction_id)}</code>\n"
            )
            if request.get("coin_discount_code"):
                base_etb = request.get("payment_base_amount_etb")
                if base_etb is not None:
                    text += f"Package price: <b>{Decimal(str(base_etb)):.2f} ETB</b>\n"
                text += f"Promo: <code>{escape(str(request['coin_discount_code']))}</code> · {Decimal(str(request.get('coin_discount_percent') or 0)):.2f}% off\n"
            if expected_etb_amount is not None:
                text += f"Minimum payment due: <b>{Decimal(str(expected_etb_amount)):.2f} ETB</b>\n"
            else:
                text += "Package price is not configured.\n"
            if request.get("payment_verification_method"):
                text += f"Check.et status: {escape(str(request.get('payment_verification_status') or 'NOT_CHECKED'))}\n"
            if request.get("payment_verification_details"):
                text += f"Check.et note: {escape(str(request['payment_verification_details'])[:350])}\n"
            if request.get("payment_input_text"):
                text += f"\n<b>Submitted SMS / link</b>\n<pre>{escape(str(request['payment_input_text'])[:1800])}</pre>\n"
            text += (
                "Review the attached evidence. Confirm recipient <b>Abedurazak Umer Imam</b>, "
                "payment date within 72 hours, and transfer amount at least the package minimum."
            )
            rows = []
            if status == "PENDING":
                rows.append([
                    _button("Approve & Credit", f"walletadmin:confirm:APPROVE:{request_id}"),
                    _button("Reject", f"walletadmin:confirm:REJECT:{request_id}"),
                ])
            rows.append([_button("Pending Top-Ups", "walletadmin:home")])
            await _show(update, text, InlineKeyboardMarkup(rows))
            receipt_opened = False
            if request.get("payment_receipt_storage_channel_id") and request.get("payment_receipt_storage_message_id"):
                try:
                    await context.bot.copy_message(
                        chat_id=update.effective_chat.id,
                        from_chat_id=int(request["payment_receipt_storage_channel_id"]),
                        message_id=int(request["payment_receipt_storage_message_id"]),
                    )
                    receipt_opened = True
                except (TelegramError, TypeError, ValueError) as exc:
                    logger.info("Stored top-up evidence could not be copied into admin review", extra={"error_type": type(exc).__name__})
            elif request.get("payment_receipt_file_id"):
                try:
                    await context.bot.send_photo(
                        chat_id=update.effective_chat.id,
                        photo=str(request["payment_receipt_file_id"]),
                        caption=f"Receipt for top-up {request_id}",
                    )
                    receipt_opened = True
                except TelegramError as exc:
                    logger.info("Top-up receipt file could not be displayed", extra={"error_type": type(exc).__name__})
            if status == "PENDING" and not receipt_opened:
                await _show(update,
                    text + "\n\nThe submitted evidence could not be retrieved. Approval is disabled until it can be reviewed.",
                    InlineKeyboardMarkup([[_button("Pending Top-Ups", "walletadmin:home")]]))
        elif data.startswith("walletadmin:confirm:"):
            _, _, decision, raw_id = data.split(":", 3)
            if decision not in {"APPROVE", "REJECT"}:
                raise ValueError("Invalid top-up decision.")
            request_id = UUID(raw_id)
            result = await service.decide_topup(request_id, update.effective_user.id, decision)
            status = result["status"]
            user_id = int(result["telegram_user_id"])
            amount = Decimal(str(result["amount"]))
            if status == "APPROVED":
                try:
                    referrals = _services(context)["referrals"]
                    await referrals.process_coin_topup_commission_jobs()
                    await referrals.notify_coin_topup_commission(request_id)
                except Exception as exc:
                    logger.info("Coin top-up referral notification could not be sent", extra={"error_type": type(exc).__name__})
                message = f"Your {amount:.2f} system coins were added. New balance: {Decimal(str(result['balance'])):.2f} coins."
                admin_message = f"Top-up approved. {amount:.2f} coins credited to user {user_id}."
            elif status == "EXPIRED":
                message = "This payment receipt is outside the 72-hour payment window. No coins were added."
                admin_message = f"Top-up expired for user {user_id}; no coins were added."
            else:
                message = f"Your {amount:.2f}-coin top-up request was rejected. Contact support if you need help."
                admin_message = f"Top-up rejected for user {user_id}."
            try:
                await context.bot.send_message(chat_id=user_id, text=message)
            except TelegramError as exc:
                logger.info("Customer could not be notified about top-up decision", extra={"error_type": type(exc).__name__})
            await _show(update, admin_message, InlineKeyboardMarkup([[_button("Pending Top-Ups", "walletadmin:home"), _button("Admin Dashboard", "mkt:main")]]))
    except (ValueError, InvalidOperation) as exc:
        await _show(update, escape(str(exc)), InlineKeyboardMarkup([
            [_button("Discount Sessions", "walletadmin:discounts"), _button("Pending Top-Ups", "walletadmin:home")],
        ]))
    except Exception as exc:
        logger.exception("Wallet administrator action failed", extra={"callback_prefix": data.split(":", 2)[:2]})
        await _show(update, "This top-up action could not be completed. Check that migration 025 is applied, refresh the request, and retry. The transaction will be recorded as pending unless the bot confirms it.", InlineKeyboardMarkup([
            [_button("Discount Sessions", "walletadmin:discounts"), _button("Pending Top-Ups", "walletadmin:home")],
        ]))


def _discount_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("Cancel", "walletadmin:discount_cancel")]])


async def show_discount_sessions(
    update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0, notice: str | None = None,
) -> None:
    service = _services(context)["wallet"]
    page_size = 8
    session_page = await service.list_discount_sessions(page, page_size + 1)
    sessions = session_page[:page_size]
    lines = [f"<b>🎟 PREMIUM COIN DISCOUNTS · PAGE {page + 1}</b>", "<i>Manage promotional sessions and AI-written campaign drafts.</i>"]
    if notice:
        lines.extend(["", escape(notice)])
    if sessions:
        for session in sessions:
            status = str(session.get("status") or "UNKNOWN").replace("_", " ").title()
            percent = Decimal(str(session.get("discount_percent") or 0))
            code = escape(str(session.get("promo_code") or ""))
            reason = escape(str(session.get("reason") or "")[:180])
            lines.append(f"\n<b>{code}</b> · {percent:.2f}% · {escape(status)}\n{reason}")
    else:
        lines.append("\nNo discount sessions yet.")

    rows: list[list[InlineKeyboardButton]] = [[_button("➕ Create Discount Code", "walletadmin:discount_create")]]
    for session in sessions:
        session_id = str(session["id"])
        code = str(session.get("promo_code") or "coin discount")
        if session.get("status") == "ACTIVE":
            rows.append([_button(f"🛑 End {code}"[:60], f"walletadmin:discount_end:{session_id}")])
        if session.get("content_post_id"):
            rows.append([_button(f"📝 Review draft · {code}"[:60], f"mkt:post:{session['content_post_id']}")])
    pager: list[InlineKeyboardButton] = []
    if page > 0:
        pager.append(_button("‹ Previous", f"walletadmin:discounts:{page - 1}"))
    if len(session_page) > page_size:
        pager.append(_button("Next ›", f"walletadmin:discounts:{page + 1}"))
    if pager:
        rows.append(pager)
    rows.extend([
        [_button("🪙 Pending Top-Ups", "walletadmin:home")],
        [_button("👑 Admin Dashboard", "mkt:main")],
    ])
    await _show(update, "\n".join(lines), InlineKeyboardMarkup(rows))


async def wallet_admin_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    action = context.user_data.get("wallet_admin_discount_pending")
    message = update.effective_message
    user = update.effective_user
    if not isinstance(action, dict) or not message or not user:
        return False
    config = _services(context)["config"]
    if not await require_admin(update, config.admin_ids):
        context.user_data.pop("wallet_admin_discount_pending", None)
        return True
    if not update.effective_chat or update.effective_chat.type != "private":
        return False

    value = (message.text or "").strip()
    if action.get("stage") == "percentage":
        try:
            percent = Decimal(value.removesuffix("%").strip()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            await message.reply_text("Send a percentage such as 10 or 15.5.", reply_markup=_discount_cancel_keyboard())
            return True
        if not percent.is_finite() or percent <= 0 or percent >= 100:
            await message.reply_text("Discount must be from 0.01% to 99.99%.", reply_markup=_discount_cancel_keyboard())
            return True
        action.update({"stage": "reason", "discount_percent": str(percent)})
        context.user_data["wallet_admin_discount_pending"] = action
        await message.reply_text(
            "Now send the reason for the promotion (3–500 characters). The AI will use it when writing the Telegram promotion.",
            reply_markup=_discount_cancel_keyboard(),
        )
        return True

    if action.get("stage") != "reason":
        context.user_data.pop("wallet_admin_discount_pending", None)
        await message.reply_text("That discount setup expired. Open Coin Discounts and start again.")
        return True
    if not 3 <= len(value) <= 500:
        await message.reply_text("Send a reason between 3 and 500 characters.", reply_markup=_discount_cancel_keyboard())
        return True

    context.user_data.pop("wallet_admin_discount_pending", None)
    await message.reply_text("Generating one promo code and one AI promotion draft…")
    try:
        from app.wallet.promotions import create_discount_promotion

        result = await create_discount_promotion(
            _services(context), user.id, Decimal(str(action["discount_percent"])), value,
        )
    except ValueError as exc:
        await message.reply_text(
            f"<b>Discount not activated</b>\n{escape(str(exc))}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[_button("Coin Discounts", "walletadmin:discounts")]]),
        )
        return True
    except Exception as exc:
        logger.exception("Telegram coin discount creation failed", extra={"error_type": type(exc).__name__})
        await message.reply_text(
            "The discount could not be created. The code is not active; check AI and database settings, then try again.",
            reply_markup=InlineKeyboardMarkup([[_button("Coin Discounts", "walletadmin:discounts")]]),
        )
        return True

    session = result["session"]
    post = result["promotion_post"]
    code = escape(str(session["promo_code"]))
    percent = Decimal(str(session["discount_percent"]))
    post_id = str(post["id"])
    text = (
        f"<b>Discount active: {percent:.2f}% off</b>\nPromo code: <code>{code}</code>\n"
        f"AI promotion draft: {escape(str(post.get('title') or 'Coin discount promotion'))}. "
        "The draft is in the content pipeline for admin review."
    )
    await message.reply_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([
        [_button("Open Promotion Draft", f"mkt:post:{post_id}")],
        [_button("Coin Discounts", "walletadmin:discounts"), _button("Admin Dashboard", "mkt:main")],
    ]))


def register_wallet_handlers(application: Application) -> None:
    application.add_handler(CallbackQueryHandler(wallet_callback, pattern=r"^wallet:"))
    application.add_handler(CallbackQueryHandler(wallet_admin_callback, pattern=r"^walletadmin:"))
    async def media_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        from app.academic_projects.telegram import project_file_input, project_payment_receipt_input

        project_pending = context.user_data.get("academic_project_pending") or {}
        if isinstance(project_pending, dict) and project_pending.get("kind") == "project_payment_receipt":
            await project_payment_receipt_input(update, context)
        elif isinstance(project_pending, dict) and project_pending.get("kind") == "file":
            await project_file_input(update, context)
        else:
            await wallet_text_input(update, context)

    from telegram.ext import MessageHandler, filters
    application.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, media_input))
