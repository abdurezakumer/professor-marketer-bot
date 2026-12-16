from __future__ import annotations

import asyncio
import calendar as month_calendar
import logging
import json
import re
import threading
import time
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from html import escape
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, TypeHandler, filters

from app.ai.base import provider_failure_hint
from app.ai.registry import close_provider
from app.ai.schemas import GenerationRequest, StructuredContent
from app.i18n import load_user_language, reply_localized, set_cached_language, translate, translate_markup
from app.marketing.analytics import format_analytics_report, period_range
from app.marketing.formatter import format_content
from app.marketing.localization import create_amharic_version
from app.marketing.reviewer import ContentReviewer
from app.publishing.worker import PublishingWorker
from app.publishing.telegram_native import cancel_post_schedule, schedule_post
from app.referrals.attribution import parse_referral_start_parameter
from app.security import require_admin

logger = logging.getLogger(__name__)
_ERROR_ALERT_LOCK = threading.Lock()
_ERROR_ALERT_LAST_SENT: dict[str, float] = {}

PROVIDERS = {"gemini": "Google Gemini", "openai": "OpenAI", "deepseek": "DeepSeek"}
CATEGORIES = {
    "educational_tips": "Educational tips",
    "research_methodology": "Research methodology",
    "academic_writing": "Academic writing",
    "referencing_formatting": "Referencing and formatting",
    "student_mistakes": "Common student mistakes",
    "student_questions": "Student questions",
    "polls_engagement": "Polls and engagement",
    "free_resources": "Free learning resources",
    "service_promotion": "Service information",
    "verified_testimonials": "Verified testimonials",
    "referral_campaigns": "Referral campaign announcements",
    "seasonal_academic": "Seasonal academic content",
    "weekly_recap": "Weekly recap",
}
_HELP_DASHBOARD_TEXT = (
    "<b>🎓 Student Help Center</b>\n"
    "<i>Your study workspace and support, all in one place.</i>\n\n"
    "📚 <b>Projects</b>\nStart a project, share your instructions and files, and follow its progress.\n\n"
    "💼 <b>Wallet &amp; referrals</b>\nManage system coins, top-ups, your referral link, and rewards.\n\n"
    "📁 <b>Your files</b>\nOpen your projects and review the materials you sent.\n\n"
    "💬 <b>Need help?</b>\nSend a private question to the support team using the button below."
)


def _services(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Any]:
    return context.application.bot_data["services"]


def _admin_id(update: Update) -> int:
    return int(update.effective_user.id)


async def _present(update: Update, text: str, keyboard: InlineKeyboardMarkup | None = None, *, parse_mode: str | None = "HTML") -> None:
    user_id = update.effective_user.id if update.effective_user else None
    text = translate(text, user_id)
    keyboard = translate_markup(keyboard, user_id)
    query = update.callback_query
    if query:
        try:
            await query.edit_message_text(text, reply_markup=keyboard, parse_mode=parse_mode, disable_web_page_preview=True)
            return
        except BadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            logger.info("Unable to edit Telegram dashboard message", extra={"error_type": type(exc).__name__})
    elif update.effective_message:
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode=parse_mode, disable_web_page_preview=True)


def _claim_error_alert(error_type: str, route: str, *, cooldown_seconds: int = 300) -> bool:
    now = time.monotonic()
    key = f"{error_type}:{route}"
    with _ERROR_ALERT_LOCK:
        if now - _ERROR_ALERT_LAST_SENT.get(key, 0.0) < cooldown_seconds:
            return False
        _ERROR_ALERT_LAST_SENT[key] = now
        stale = [item for item, sent_at in _ERROR_ALERT_LAST_SENT.items() if now - sent_at > cooldown_seconds * 4]
        for item in stale:
            _ERROR_ALERT_LAST_SENT.pop(item, None)
        return True


async def _telegram_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log uncaught update failures, provide a safe user response, and alert admins with cooldown."""
    error = context.error
    error_type = type(error).__name__ if error else "UnknownError"
    update_id = getattr(update, "update_id", None)
    user = getattr(update, "effective_user", None)
    callback = getattr(update, "callback_query", None)
    callback_data = getattr(callback, "data", "") if callback else ""
    route = str(callback_data).split(":", 1)[0][:32] if callback_data else "message"
    error_ref = uuid4().hex[:10].upper()
    log_context = {
        "error_ref": error_ref,
        "error_type": error_type,
        "telegram_update_id": update_id if isinstance(update_id, int) else None,
        "telegram_user_id": getattr(user, "id", None),
        "route": route,
    }
    if error:
        logger.error(
            "Unhandled Telegram update exception",
            extra=log_context,
            exc_info=(type(error), error, error.__traceback__),
        )
    else:
        logger.error("Telegram error handler received an update without an exception", extra=log_context)

    services = context.application.bot_data.get("services", {})
    config = services.get("config") if isinstance(services, dict) else None
    if config and _claim_error_alert(error_type, route):
        for admin_id in config.admin_ids:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=f"⚠️ Bot action error · <code>{error_ref}</code>\nArea: {escape(route)} · Error: {escape(error_type)}\nSee application logs for the traceback.",
                    parse_mode="HTML",
                )
            except TelegramError:
                logger.warning("Administrator could not be notified about an update failure", extra={"error_ref": error_ref})

    if isinstance(update, Update) and update.effective_chat and update.effective_chat.type == "private":
        try:
            if update.callback_query:
                try:
                    await update.callback_query.answer(f"Action failed ({error_ref}). Please try again.", show_alert=True)
                except TelegramError:
                    await context.bot.send_message(
                        chat_id=update.effective_chat.id,
                        text=f"Sorry, that action did not finish. Please try again. Support reference: {error_ref}",
                    )
            elif update.effective_message:
                await update.effective_message.reply_text(
                    f"Sorry, that action did not finish. Please try again. Support reference: {error_ref}"
                )
        except TelegramError:
            logger.info("Could not show the Telegram update error to its user", extra={"error_ref": error_ref})


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _help_dashboard_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("💼 Wallet", "wallet:home"), _button("✍️ Start Writing", "user:write")],
        [_button("📁 My Projects", "user:files"), _button("👥 Referrals", "ref:home")],
        [_button("🆘 Message Support", "user:support"), _button("🏠 Main Dashboard", "user:main")],
    ])


def _main_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [_button("🧠 Marketing Manager", "mkt:manager"), _button("⚙️ AI Provider", "mkt:provider")],
        [_button("✨ Create Post", "mkt:generate"), _button("📝 Content Pipeline", "mkt:pipeline:0")],
        [_button("🗓 Content Calendar", "mkt:calendar:0"), _button("⏰ Scheduled Posts", "mkt:scheduled:0")],
        [_button("📣 Published Posts", "mkt:published:0"), _button("🎯 Marketing Strategy", "mkt:strategy")],
        [_button("📊 Analytics", "mkt:analytics"), _button("🩺 System Status", "mkt:status")],
        [_button("📡 Required Channels", "channel:admin")],
        [_button("🪙 Coin Top-Ups", "walletadmin:home"), _button("🎟 Coin Discounts", "walletadmin:discounts")],
        [_button("👥 Referral Program", "refadmin:home")],
        [_button("💎 CRM & Customers", "crma:home")],
        [_button("📋 Academic Projects", "project:admin:list")],
        [_button("👩‍💻 Project Staff", "project:admin:staff")],
    ]
    return InlineKeyboardMarkup(rows)


def _admin_dashboard_keyboard(config: Any) -> InlineKeyboardMarkup:
    rows = [list(row) for row in _main_keyboard().inline_keyboard]
    if config.admin_mini_app_url:
        rows.insert(0, [InlineKeyboardButton("🌐 Open Admin Mini App", web_app=WebAppInfo(url=config.admin_mini_app_url))])
    return InlineKeyboardMarkup(rows)


def _customer_dashboard_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("💼 Wallet", "wallet:home"), _button("✍️ Start Writing", "user:write")],
        [_button("📁 My Files", "user:files"), _button("👥 Referrals", "ref:home")],
        [_button("⚙️ Settings", "crm:prefs"), _button("🆘 Help & Support", "user:help")],
    ])


async def _customer_dashboard_keyboard_for(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> InlineKeyboardMarkup:
    rows = [list(row) for row in _customer_dashboard_keyboard().inline_keyboard]
    user_app_url = _services(context)["config"].user_mini_app_url
    if user_app_url:
        rows.insert(0, [InlineKeyboardButton("✨ My Space · Mini App", web_app=WebAppInfo(url=user_app_url))])
    try:
        if await _services(context)["academic_projects"].is_active_staff(user_id):
            rows.append([_button("📬 Project Offers", "project:staff:offers")])
    except Exception as exc:
        logger.info("Could not check project staff dashboard access", extra={"error_type": type(exc).__name__})
    return InlineKeyboardMarkup(rows)


async def _customer_referral_rows(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> list[dict[str, Any]] | None:
    try:
        return await _services(context)["referrals"].dashboard(user_id)
    except Exception as exc:
        logger.warning("Unable to load customer referral balance", extra={"error_type": type(exc).__name__})
        return None


def _customer_balance_summary(rows: list[dict[str, Any]] | None, config: Any) -> tuple[str, int | None]:
    if rows is None:
        return "unavailable", None
    balances: dict[str, Decimal] = {}
    referral_count = 0
    for row in rows:
        currency = str(row.get("currency") or config.default_referral_currency).upper()
        try:
            balances[currency] = balances.get(currency, Decimal("0")) + Decimal(str(row.get("available_balance") or 0))
        except (InvalidOperation, ValueError):
            logger.warning("Invalid referral balance returned for customer dashboard")
        try:
            referral_count += int(row.get("total_referrals") or 0)
        except (TypeError, ValueError):
            pass
    if not balances:
        balances[config.default_referral_currency] = Decimal("0")
    balance_text = " · ".join(f"{amount:.2f} {currency}" for currency, amount in sorted(balances.items()))
    return balance_text, referral_count


async def _customer_dashboard_text(
    context: ContextTypes.DEFAULT_TYPE,
    user: Any,
    welcome_text: str = "",
) -> str:
    config = _services(context)["config"]
    referral_rows = await _customer_referral_rows(context, user.id)
    _, referral_count = _customer_balance_summary(referral_rows, config)
    try:
        balance = f"{await _services(context)['wallet'].balance(user.id):.2f} system coins"
    except Exception as exc:
        logger.warning("Unable to load customer system coin balance", extra={"error_type": type(exc).__name__})
        balance = "unavailable"
    name = str(getattr(user, "first_name", "") or getattr(user, "full_name", "") or "there")
    name = " ".join(name.split())[:80]
    referrals = str(referral_count) if referral_count is not None else "unavailable"
    lines = [
        "<b>🎓 PROFESSOR MARKETER</b>",
        "<i>Your personal academic workspace</i>",
        "",
        f"👋 Welcome, <b>{escape(name)}</b>",
        "",
        "<b>✦ ACCOUNT OVERVIEW</b>",
        f"🪙 Coin balance  ·  <b>{escape(balance)}</b>",
        f"👥 Referrals  ·  <b>{escape(referrals)}</b>",
    ]
    if welcome_text:
        lines.extend(["", f"✨ {escape(welcome_text)}"])
    lines.extend(["", "━━━━━━━━━━━━━━", "<i>Choose a service to continue</i>"])
    return "\n".join(lines)


async def _present_start_dashboard(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    keyboard: InlineKeyboardMarkup,
) -> None:
    existing = context.user_data.get("required_join_message")
    if existing and not update.callback_query:
        try:
            await context.bot.edit_message_text(
                chat_id=existing[0], message_id=existing[1], text=text,
                reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True,
            )
            context.user_data.pop("required_join_message", None)
            return
        except TelegramError as exc:
            logger.info("Unable to replace the automatic channel join screen", extra={"error_type": type(exc).__name__})
    context.user_data.pop("required_join_message", None)
    await _present(update, text, keyboard, parse_mode="HTML")


def _back() -> list[InlineKeyboardButton]:
    return [_button("Back", "mkt:main")]


def _start_parameter_from_update(update: Update) -> str:
    message = update.effective_message
    text = (message.text or "").strip() if message else ""
    if not text:
        return ""
    command, _, arguments = text.partition(" ")
    if command.split("@", 1)[0].casefold() != "/start":
        return ""
    return arguments.split(maxsplit=1)[0][:128] if arguments.strip() else ""


async def _remember_start_parameter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    parameter = _start_parameter_from_update(update)
    if not user or not parameter:
        return
    context.user_data["pending_start_parameter"] = parameter
    try:
        await _services(context)["channel_access"].save_pending_start(user.id, parameter)
    except Exception as exc:
        logger.warning("Could not persist pending Telegram start parameter", extra={"error_type": type(exc).__name__})


async def _take_start_parameter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str:
    user = update.effective_user
    parameter = str(context.user_data.pop("pending_start_parameter", "") or "")
    if user:
        try:
            parameter = await _services(context)["channel_access"].consume_pending_start(user.id) or parameter
        except Exception as exc:
            logger.warning("Could not consume pending Telegram start parameter", extra={"error_type": type(exc).__name__})
    return parameter or _start_parameter_from_update(update)


async def _complete_start(update: Update, context: ContextTypes.DEFAULT_TYPE, start_parameter: str) -> None:
    user = update.effective_user
    referral_result = None
    welcome_text = "Welcome. This bot shares academic learning tips and information about available support. Use /help to see what is available."
    if user:
        try:
            await _services(context)["content"].log_event(
                "bot_start", user.id, {"start_parameter": start_parameter} if start_parameter else {},
            )
        except Exception:
            logger.exception("Unable to record Telegram bot-start event")
        referral_code = parse_referral_start_parameter(start_parameter)
        if referral_code:
            try:
                referral_result = await _services(context)["referrals"].attribute_start(referral_code, user.id)
                if referral_result and referral_result.get("outcome") == "ATTRIBUTED":
                    welcome_text = "Your referral was recorded. Rewards depend on the campaign's qualifying conditions and a verified eligible purchase."
                    try:
                        campaign = await _services(context)["referrals"].campaign(UUID(referral_result["campaign_id"]))
                        landing_message = (campaign or {}).get("landing_message")
                        if landing_message:
                            welcome_text = f"{landing_message}\n\n{welcome_text}"
                    except Exception:
                        logger.exception("Unable to load the referral campaign welcome message")
                    try:
                        referrer_id = int(referral_result["referrer_telegram_user_id"])
                        try:
                            set_cached_language(referrer_id, await _services(context)["crm"].language(referrer_id))
                        except Exception:
                            pass
                        await context.bot.send_message(
                            chat_id=referrer_id,
                            text=translate("A new bot start was recorded through your referral link. A reward is considered only after a verified qualifying payment.", referrer_id),
                        )
                    except TelegramError:
                        logger.info("Referral participant could not be notified about a new attribution")
            except Exception:
                logger.exception("Unable to process Telegram referral start")
        try:
            await _services(context)["crm"].capture_customer(
                user.id, user.username, user.full_name or user.first_name or "Telegram customer", start_parameter,
            )
        except Exception as exc:
            logger.warning("CRM customer capture unavailable", extra={"error_type": type(exc).__name__})
    chat = update.effective_chat
    config = _services(context)["config"]
    if user and chat and chat.type == "private" and user.id in config.admin_ids:
        dashboard_text = (
            "<b>👑 PROFESSOR MARKETER</b>\n"
            "<i>Administrator Control Center</i>\n\n"
            f"✨ {escape(welcome_text)}\n\n"
            "━━━━━━━━━━━━━━\n"
            "<b>🧭 Choose a workspace</b>\n"
            "Manage content, projects, referrals, customers, and system settings."
        )
        if not config.admin_mini_app_url:
            dashboard_text += "\n\n<i>🌐 Admin Mini App is unavailable until its public HTTPS URL is configured.</i>"
        await _present_start_dashboard(update, context, dashboard_text, _admin_dashboard_keyboard(config))
    elif chat and chat.type == "private":
        if user and await _route_user_mini_app_start(update, context, start_parameter):
            return
        dashboard_text = await _customer_dashboard_text(context, user, welcome_text) if user else "Main Dashboard"
        keyboard = await _customer_dashboard_keyboard_for(context, user.id) if user else _customer_dashboard_keyboard()
        await _present_start_dashboard(update, context, dashboard_text, keyboard)
    else:
        await _present(update, welcome_text, parse_mode=None)


async def _route_user_mini_app_start(
    update: Update, context: ContextTypes.DEFAULT_TYPE, start_parameter: str,
) -> bool:
    """Open the requested customer workflow from a Mini App Telegram deep link."""
    user = update.effective_user
    if not user or user.id in _services(context)["config"].admin_ids:
        return False
    if start_parameter in {"web_wallet", "web_projects", "web_write", "web_referrals", "web_help", "web_support"}:
        if start_parameter == "web_wallet":
            from app.wallet.telegram import show_user_wallet
            await show_user_wallet(update, context)
        elif start_parameter == "web_projects":
            from app.academic_projects.telegram import show_user_projects
            await show_user_projects(update, context)
        elif start_parameter == "web_write":
            from app.academic_projects.telegram import start_project_types
            await start_project_types(update, context)
        elif start_parameter == "web_referrals":
            from app.telegram.referral_handlers import start_referrals_command
            await start_referrals_command(update, context)
        elif start_parameter == "web_help":
            await _present(update, _HELP_DASHBOARD_TEXT, _help_dashboard_keyboard())
        else:
            context.user_data["customer_dashboard_pending"] = "support_request"
            await _present(
                update,
                "Send your support question in one message (2–1,500 characters). It will be shared privately with the configured support team.",
                InlineKeyboardMarkup([[_button("Cancel", "user:cancel"), _button("Main Dashboard", "user:main")]]),
                parse_mode=None,
            )
        return True

    package_match = re.fullmatch(r"coin_(50|100|200|500|1000|3000)(?:_([A-Za-z0-9-]{6,31}))?", start_parameter)
    if package_match:
        from app.wallet.telegram import start_topup_package
        await start_topup_package(update, context, int(package_match.group(1)), package_match.group(2) or "")
        return True

    project_match = re.fullmatch(r"p_([0-9a-fA-F-]{36})", start_parameter)
    if project_match:
        project_id = project_match.group(1)
        repo = _services(context)["academic_projects"]
        if await repo.is_active_staff(user.id):
            project = await repo.get_for_staff(project_id, user.id)
            if project:
                from app.academic_projects.telegram import _staff_project_detail
                await _staff_project_detail(update, context, project)
                return True
        project = await repo.get_for_user(project_id, user.id)
        if project:
            from app.academic_projects.telegram import _show_project_dashboard
            await _show_project_dashboard(update, context, project)
            return True
    return False


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("customer_dashboard_pending", None)
    context.user_data.pop("academic_project_pending", None)
    context.user_data.pop("wallet_pending", None)
    await _complete_start(update, context, await _take_start_parameter(update, context))


async def user_dashboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = update.effective_user
    if not query or not user:
        return
    if not update.effective_chat or update.effective_chat.type != "private":
        await query.answer(translate("Open the bot in a private chat to use your dashboard.", user.id), show_alert=True)
        return

    await query.answer()
    data = query.data or ""
    context.user_data.pop("academic_project_pending", None)
    if data != "user:wallet":
        context.user_data.pop("wallet_pending", None)
    if data == "user:main":
        context.user_data.pop("customer_dashboard_pending", None)
        await _present(update, await _customer_dashboard_text(context, user), await _customer_dashboard_keyboard_for(context, user.id))
    elif data == "user:wallet":
        context.user_data.pop("customer_dashboard_pending", None)
        context.user_data.pop("wallet_pending", None)
        from app.wallet.telegram import show_user_wallet

        await show_user_wallet(update, context)
    elif data == "user:write":
        from app.academic_projects.telegram import start_project_types

        await start_project_types(update, context)
    elif data == "user:files":
        context.user_data.pop("customer_dashboard_pending", None)
        from app.academic_projects.telegram import show_user_projects

        await show_user_projects(update, context)
    elif data == "user:help":
        context.user_data.pop("customer_dashboard_pending", None)
        await _present(update, _HELP_DASHBOARD_TEXT, _help_dashboard_keyboard())
    elif data in {"user:support", "user:cancel"}:
        if data == "user:cancel":
            context.user_data.pop("customer_dashboard_pending", None)
            await _present(update, await _customer_dashboard_text(context, user), await _customer_dashboard_keyboard_for(context, user.id))
        else:
            context.user_data["customer_dashboard_pending"] = "support_request"
            await _present(
                update,
                "Send your support question in one message (2–1,500 characters). It will be shared privately with the bot's configured administrators.",
                InlineKeyboardMarkup([[_button("Cancel", "user:cancel"), _button("Main Dashboard", "user:main")]]),
                parse_mode=None,
            )


async def _channel_membership(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    channels = await _services(context)["channel_access"].required_channels()
    return await _channel_membership_for_user(context.bot, channels, user_id)


async def _channel_membership_for_user(
    bot: Any,
    channels: list[dict[str, Any]],
    user_id: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    missing: list[dict[str, Any]] = []
    for channel in channels:
        for attempt in range(2):
            try:
                member = await bot.get_chat_member(channel["telegram_chat_id"], user_id)
                joined = member.status in {"creator", "administrator", "member"}
                if member.status == "restricted":
                    joined = bool(getattr(member, "is_member", False))
                if not joined:
                    missing.append(channel)
                break
            except (BadRequest, Forbidden) as exc:
                description = str(exc).casefold()
                needs_admin = any(phrase in description for phrase in ("member list is inaccessible", "not enough rights", "bot is not a member"))
                kind = "bot_admin_required" if needs_admin else "configuration_error"
                logger.warning("Could not check required Telegram channel membership", extra={"error_type": type(exc).__name__, "kind": kind})
                return missing, {"kind": kind, "channel": channel}
            except TelegramError as exc:
                if attempt == 0:
                    await asyncio.sleep(1)
                    continue
                logger.warning("Telegram channel membership check failed after automatic retry", extra={"error_type": type(exc).__name__})
                return missing, {"kind": "temporarily_unavailable", "channel": channel}
    return missing, None


def _start_membership_monitor(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    # Vercel Functions are request-scoped. The scheduled runtime checks this durable marker
    # and opens the dashboard after membership is confirmed.
    context.user_data["membership_check_pending"] = True


async def _show_channel_join(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    channels: list[dict[str, Any]],
    *,
    verification_error: dict[str, Any] | None = None,
) -> None:
    lines = ["📢 <b>Required channel access</b>", "━━━━━━━━━━━━━━━━━━"]
    if verification_error and verification_error.get("kind") == "bot_admin_required":
        blocked_title = escape(str(verification_error["channel"].get("title") or "this channel"))
        lines.append(f"⚠️ I can't verify membership in <b>{blocked_title}</b> because the bot needs administrator access there.")
        lines.append("Ask a channel administrator to make this bot an administrator so membership can be checked automatically.")
    elif verification_error and verification_error.get("kind") == "configuration_error":
        blocked_title = escape(str(verification_error["channel"].get("title") or "this channel"))
        lines.append(f"⚠️ Telegram rejected the membership check for <b>{blocked_title}</b>. Ask the bot administrator to review its channel settings.")
    elif verification_error:
        lines.append("I'm checking automatically. Your dashboard will open as soon as Telegram responds.")
    else:
        lines.append("Join the channel to continue. I'll check automatically and open your dashboard when Telegram confirms your membership.")
    rows = []
    for channel in channels:
        title = escape(str(channel.get("title") or channel.get("telegram_chat_id") or "Required channel"))
        invite_url = str(channel.get("invite_url") or "")
        if invite_url:
            rows.append([InlineKeyboardButton(f"Join {title}"[:64], url=invite_url)])
        else:
            lines.append(f"• {title} — ask an administrator for an invite link.")
    keyboard = InlineKeyboardMarkup(rows) if rows else None
    text = "\n".join(lines)
    query = update.callback_query
    if query:
        await _present(update, text, keyboard)
        if query.message:
            context.user_data["required_join_message"] = (query.message.chat_id, query.message.message_id)
        return

    message = update.effective_message
    existing = context.user_data.get("required_join_message")
    if existing:
        chat_id, message_id = existing
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text, reply_markup=keyboard,
                parse_mode="HTML", disable_web_page_preview=True,
            )
            return
        except TelegramError as exc:
            logger.info("Unable to edit the existing channel join message", extra={"error_type": type(exc).__name__})
    if message:
        sent = await message.reply_text(text, reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True)
        context.user_data["required_join_message"] = (sent.chat_id, sent.message_id)


async def required_channel_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or chat.type != "private":
        return

    start_parameter = _start_parameter_from_update(update)
    channels = await _services(context)["channel_access"].required_channels()
    if start_parameter and channels:
        await _remember_start_parameter(update, context)
    if not channels:
        return

    query = update.callback_query
    if query and query.data == "channel:check":
        await query.answer("Checking automatically…")
        missing, verification_error = await _channel_membership(context, user.id)
        if verification_error:
            if verification_error["kind"] == "temporarily_unavailable":
                _start_membership_monitor(update, context)
                raise ApplicationHandlerStop
            await _show_channel_join(update, context, channels, verification_error=verification_error)
            raise ApplicationHandlerStop
        if missing:
            await _show_channel_join(update, context, missing)
            _start_membership_monitor(update, context)
            raise ApplicationHandlerStop
        context.user_data.pop("membership_monitor_id", None)
        context.user_data.pop("membership_check_pending", None)
        context.user_data.pop("required_join_message", None)
        await _complete_start(update, context, await _take_start_parameter(update, context))
        raise ApplicationHandlerStop

    missing, verification_error = await _channel_membership(context, user.id)
    if verification_error:
        if query:
            if verification_error["kind"] == "temporarily_unavailable":
                await query.answer("Checking automatically…")
                _start_membership_monitor(update, context)
                raise ApplicationHandlerStop
            if verification_error["kind"] == "bot_admin_required":
                alert = "The bot needs administrator access to verify this channel."
            elif verification_error["kind"] == "configuration_error":
                alert = "The channel settings need review by the bot administrator."
            else:
                alert = "Membership is being checked automatically."
            await query.answer(alert, show_alert=True)
        if verification_error["kind"] == "temporarily_unavailable":
            _start_membership_monitor(update, context)
        else:
            await _show_channel_join(update, context, channels, verification_error=verification_error)
        raise ApplicationHandlerStop
    if missing:
        if query:
            await query.answer("Join the required channel. I'll check automatically after you join.", show_alert=True)
        await _show_channel_join(update, context, missing)
        _start_membership_monitor(update, context)
        raise ApplicationHandlerStop
    context.user_data.pop("membership_monitor_id", None)
    context.user_data.pop("membership_check_pending", None)


def _channel_admin_keyboard(records: list[dict[str, Any]], manageable: bool) -> InlineKeyboardMarkup:
    rows = []
    for channel in records:
        if channel.get("id") and channel.get("is_active"):
            title = str(channel.get("title") or channel.get("telegram_chat_id") or "Channel")[:32]
            rows.append([_button(f"Remove {title}", f"channel:remove:{channel['id']}")])
    if manageable:
        rows.append([_button("➕ Add required channel", "channel:add")])
    rows.append([_button("⬅️ Back", "mkt:main"), _button("🏠 Main Menu", "mkt:main")])
    return InlineKeyboardMarkup(rows)


def _channel_admin_text(records: list[dict[str, Any]], manageable: bool) -> str:
    lines = ["<b>Required Channels</b>", "━━━━━━━━━━━━━━━━━━"]
    active = [row for row in records if row.get("is_active", True)]
    if active:
        for channel in active:
            lines.append(f"• {escape(str(channel.get('title') or channel.get('telegram_chat_id')))} · <code>{escape(str(channel.get('telegram_chat_id')))}</code>")
    else:
        lines.append("No required channels are configured.")
    if not manageable:
        lines.append("\nApply <code>migrations/004_telegram_access.sql</code> to manage channels here. Environment-configured channels remain active.")
    return "\n".join(lines)


async def _show_required_channels(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    records, manageable = await _services(context)["channel_access"].channel_records()
    await _present(update, _channel_admin_text(records, manageable), _channel_admin_keyboard(records, manageable))
    if update.callback_query and update.callback_query.message:
        context.user_data["channel_admin_message"] = (
            update.callback_query.message.chat_id, update.callback_query.message.message_id,
        )


async def channel_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    if not await require_admin(update, _services(context)["config"].admin_ids):
        return
    await query.answer()
    data = query.data or ""
    try:
        access = _services(context)["channel_access"]
        if data == "channel:admin":
            context.user_data.pop("pending_channel_admin_input", None)
            await _show_required_channels(update, context)
        elif data == "channel:add":
            records, manageable = await access.channel_records()
            if not manageable:
                await _present(update, _channel_admin_text(records, manageable), _channel_admin_keyboard(records, manageable))
                return
            context.user_data.pop("pending_action", None)
            context.user_data["pending_channel_admin_input"] = True
            await _present(
                update,
                "Send <code>@channel | https://t.me/channel | Channel name</code>. For a private channel, include its invite URL and numeric chat ID. The bot must be an administrator there.",
                InlineKeyboardMarkup([[_button("Cancel", "channel:admin"), _button("Main Menu", "mkt:main")]]),
            )
            context.user_data["channel_admin_message"] = (query.message.chat_id, query.message.message_id)
        elif data.startswith("channel:remove:"):
            await access.remove_channel(data.split(":", 2)[2])
            await _show_required_channels(update, context)
        else:
            await _show_required_channels(update, context)
    except Exception as exc:
        logger.exception("Required channel administrator action failed")
        await _present(update, f"<b>Channel settings could not be updated.</b>\n{escape(str(exc))[:300]}", InlineKeyboardMarkup([[_button("Back", "channel:admin"), _button("Main Menu", "mkt:main")]]))


async def channel_admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.user_data.get("pending_channel_admin_input") or not update.effective_message or not update.effective_user:
        return
    if update.effective_user.id not in _services(context)["config"].admin_ids:
        context.user_data.pop("pending_channel_admin_input", None)
        return

    text = (update.effective_message.text or "").strip()
    result_message = "Channel could not be added. Check the details and try again."
    try:
        parts = [part.strip() for part in text.split("|", 2)]
        if not parts[0] or len(parts[0]) > 128:
            raise ValueError("Enter a channel username or numeric chat ID.")
        chat = await context.bot.get_chat(parts[0])
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        if bot_member.status not in {"administrator", "creator"}:
            raise ValueError("Make the bot an administrator in that channel first.")
        invite_url = parts[1] if len(parts) > 1 else ""
        if not invite_url:
            invite_url = getattr(chat, "invite_link", None) or (f"https://t.me/{chat.username}" if chat.username else "")
        invite = urlsplit(invite_url)
        if invite.scheme != "https" or invite.hostname not in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
            raise ValueError("A valid HTTPS Telegram invite link is required for this channel.")
        title = parts[2] if len(parts) > 2 else (getattr(chat, "title", None) or getattr(chat, "username", None) or str(chat.id))
        await _services(context)["channel_access"].add_channel(str(chat.id), title[:120], invite_url, update.effective_user.id)
        result_message = f"<b>Required channel added.</b>\n{escape(title)} is now checked for every private chat interaction."
    except ValueError as exc:
        result_message = f"<b>Channel not added.</b>\n{escape(str(exc))}"
    except Exception as exc:
        logger.exception("Unable to add a required Telegram channel", extra={"error_type": type(exc).__name__})
        result_message = "<b>Channel not added.</b>\nCheck that the bot is an administrator and that migration 004 has been applied."
    finally:
        context.user_data.pop("pending_channel_admin_input", None)
        try:
            await update.effective_message.delete()
        except TelegramError:
            pass

    destination = context.user_data.get("channel_admin_message")
    if destination:
        records, manageable = await _services(context)["channel_access"].channel_records()
        text = _channel_admin_text(records, manageable)
        keyboard = _channel_admin_keyboard(records, manageable)
        if result_message.startswith("<b>"):
            text += "\n\n" + result_message
        try:
            await context.bot.edit_message_text(
                chat_id=destination[0], message_id=destination[1], text=text,
                reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True,
            )
        except TelegramError as exc:
            logger.info("Unable to edit required channel admin screen", extra={"error_type": type(exc).__name__})


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await _present(update, _HELP_DASHBOARD_TEXT, _help_dashboard_keyboard())


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config = _services(context)["config"]
    if not await require_admin(update, config.admin_ids):
        return
    context.user_data.pop("pending_action", None)
    context.user_data.pop("wallet_admin_discount_pending", None)
    message = (
        "<b>👑 ADMIN CONTROL CENTER</b>\n"
        "<i>Premium workspace · all operations in one place</i>\n\n"
        "━━━━━━━━━━━━━━\n"
        "<b>🧭 Select a department</b>\n"
        "Content · campaigns · customers · projects · system"
    )
    if not config.admin_mini_app_url:
        message += "\n\n<i>🌐 Admin Mini App is unavailable until its public HTTPS URL is configured.</i>"
    await _present(update, message, _admin_dashboard_keyboard(config))


async def health_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config = _services(context)["config"]
    if not await require_admin(update, config.admin_ids):
        return
    await _show_status(update, context)


async def _show_provider_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    services = _services(context)
    active = await services["settings"].active_provider()
    configured = " · ".join(f"{name}: {'Configured' if services['registry'].is_configured(key) else 'Not configured'}" for key, name in PROVIDERS.items())
    text = (
        "<b>⚙️ AI PROVIDER STUDIO</b>\n"
        f"\n🤖 Active: <b>{escape(PROVIDERS.get(active['active_provider'], active['active_provider']))}</b> / {escape(active['active_model_display_name'])}\n"
        f"🔐 {configured}\n\n<i>Choose a provider catalog. Selecting a model does not run a connection test.</i>"
    )
    rows = [[_button(f"🤖 {PROVIDERS[key]}", f"mkt:provider:{key}")] for key in PROVIDERS]
    rows.extend([[_button("🧪 Test Connection", "mkt:test"), _button("🔎 View Configuration", "mkt:view")], _back()])
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _show_models(update: Update, context: ContextTypes.DEFAULT_TYPE, provider_key: str, page: int = 0) -> None:
    services = _services(context)
    if provider_key not in PROVIDERS:
        await _present(update, "That provider is not available.", InlineKeyboardMarkup([_back()]))
        return
    if not services["registry"].is_configured(provider_key):
        await _present(
            update,
            f"<b>{escape(PROVIDERS[provider_key])}</b>\nNo API key is configured. Add <code>{provider_key.upper()}_API_KEY</code> to the runtime environment, then restart the bot.",
            InlineKeyboardMarkup([_back()]),
        )
        return
    models = await services["settings"].models(provider_key)
    active = await services["settings"].active_provider()
    if not models:
        await _present(update, "No enabled models are available for this provider. Update the model catalog in Supabase.", InlineKeyboardMarkup([_back()]))
        return
    page_size = 8
    page_count = max(1, (len(models) + page_size - 1) // page_size)
    page = max(0, min(page, page_count - 1))
    visible_models = models[page * page_size:(page + 1) * page_size]
    rows = []
    for model in visible_models:
        mark = " ✓" if active["active_provider"] == provider_key and active["active_model_id"] == model["model_id"] else ""
        rows.append([_button(f"{'✅' if mark else '🤖'} {str(model['display_name'])[:54]}", f"mkt:model:{provider_key}:{model['model_id']}")])
    navigation = []
    if page > 0:
        navigation.append(_button("‹ Previous", f"mkt:models:{provider_key}:{page - 1}"))
    if page + 1 < page_count:
        navigation.append(_button("Next ›", f"mkt:models:{provider_key}:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.append(_back())
    await _present(update, f"<b>🤖 {escape(PROVIDERS[provider_key])} MODEL CATALOG</b>\n<i>Page {page + 1} of {page_count} · choose a model</i>", InlineKeyboardMarkup(rows))


async def _test_provider(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    services = _services(context)
    active = await services["settings"].active_provider()
    provider_key = active["active_provider"]
    if not services["registry"].is_configured(provider_key):
        await _present(update, f"{PROVIDERS.get(provider_key, provider_key)} is selected, but its API key is not configured.", InlineKeyboardMarkup([_back()]))
        return
    await _present(update, "Testing the selected provider…", InlineKeyboardMarkup([_back()]))
    provider = None
    try:
        provider = services["registry"].create(provider_key)
        response = await provider.test_connection(active["active_model_id"])
        await services["settings"].audit(
            _admin_id(update), "ai_provider_test_succeeded", "ai_provider_settings", "global",
            new={"provider": provider_key, "model_id": active["active_model_id"]},
        )
        await _present(update, f"Connection test succeeded for {escape(provider_key)} / <code>{escape(active['active_model_id'])}</code>.", InlineKeyboardMarkup([_back()]))
    except Exception as exc:
        logger.warning("Provider connection test failed", extra={"provider": provider_key, "error_type": type(exc).__name__})
        hint = provider_failure_hint(exc)
        await services["settings"].audit(
            _admin_id(update), "ai_provider_test_failed", "ai_provider_settings", "global",
            new={"provider": provider_key, "model_id": active["active_model_id"], "error_type": type(exc).__name__},
        )
        await _present(update,
            f"Provider test failed: {escape(hint)} The active selection was not changed.",
            InlineKeyboardMarkup([_back()]))
    finally:
        if provider is not None:
            await close_provider(provider)


async def _view_provider(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    services = _services(context)
    active = await services["settings"].active_provider()
    model = await services["settings"].model(active["active_provider"], active["active_model_id"])
    configured = "Configured" if services["registry"].is_configured(active["active_provider"]) else "Not configured"
    verified = (model or {}).get("last_verified_at") or "not verified"
    await _present(
        update,
        f"<b>Current AI configuration</b>\nProvider: {escape(PROVIDERS.get(active['active_provider'], active['active_provider']))} ({configured})\nDisplay name: {escape(active['active_model_display_name'])}\nAPI model ID: <code>{escape(active['active_model_id'])}</code>\nCatalog verified: {escape(str(verified))}\nLive connection: not tested in this view.",
        InlineKeyboardMarkup([_back()]),
    )


async def _generate_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = []
    choices = list(CATEGORIES.items())
    for index in range(0, len(choices), 2):
        rows.append([_button(label, f"mkt:category:{key}") for key, label in choices[index:index + 2]])
    rows.append([_button("🇪🇹 Generate Amharic post", "mkt:generate_am")])
    rows.append(_back())
    await _present(update, "<b>Generate a post</b>\nChoose a category. You can enter a topic or ask the AI to propose one.", InlineKeyboardMarkup(rows))


async def _generate_amharic_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = []
    choices = list(CATEGORIES.items())
    for index in range(0, len(choices), 2):
        rows.append([_button(label, f"mkt:category_am:{key}") for key, label in choices[index:index + 2]])
    rows.append(_back())
    await _present(update, "<b>🇪🇹 Create an Amharic post</b>\nChoose a category. The draft will be written in Amharic for review.", InlineKeyboardMarkup(rows))


async def _category_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str, language: str | None = None) -> None:
    if category not in CATEGORIES:
        await _present(update, "Unknown content category.", InlineKeyboardMarkup([_back()]))
        return
    suffix = "_am" if language else ""
    rows = [
        [_button("Enter a topic", f"mkt:topic{suffix}:{category}:1"), _button("AI proposes topic", f"mkt:ai_topic{suffix}:{category}:1")],
        [_button("2 alternatives", f"mkt:topic{suffix}:{category}:2"), _button("3 alternatives", f"mkt:topic{suffix}:{category}:3")],
        [_button("AI proposes 2", f"mkt:ai_topic{suffix}:{category}:2"), _button("AI proposes 3", f"mkt:ai_topic{suffix}:{category}:3")],
        _back(),
    ]
    label = f"{CATEGORIES[category]} · Amharic" if language else CATEGORIES[category]
    await _present(update, f"<b>{escape(label)}</b>\nChoose how to start.", InlineKeyboardMarkup(rows))


async def _begin_generation(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str, alternatives: int, topic: str | None, language: str | None = None) -> None:
    config = _services(context)["config"]
    if alternatives > min(config.max_alternatives_per_request, 5):
        await _present(update, f"The configured limit is {config.max_alternatives_per_request} alternatives.", InlineKeyboardMarkup([_back()]))
        return
    if topic is None:
        context.user_data["pending_action"] = {"kind": "generate_topic", "category": category, "alternatives": alternatives, "language": language}
        await _present(update, "Send the post topic in one message. Keep it under 300 characters.", InlineKeyboardMarkup([_back()]), parse_mode=None)
        return
    await _generate_posts(update, context, category, alternatives, topic, language=language)


async def _generate_posts(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str, alternatives: int, topic: str | None, calendar_slot: dict[str, Any] | None = None, language: str | None = None) -> None:
    services = _services(context)
    await _present(update, "Generating and reviewing the draft…", InlineKeyboardMarkup([_back()]))
    request = GenerationRequest(
        topic=topic,
        category=calendar_slot.get("category") if calendar_slot else category,
        objective=calendar_slot.get("objective", "educate") if calendar_slot else _objective_for(category),
        language=language,
        alternatives=alternatives,
        calendar_slot_id=UUID(calendar_slot["id"]) if calendar_slot else None,
    )
    try:
        posts = await services["generator"].generate(request, _admin_id(update))
        if calendar_slot:
            await services["content"].mark_calendar_generated(UUID(calendar_slot["id"]))
        lines = [f"<b>✅ {len(posts)} draft{'s' if len(posts) != 1 else ''} added to the approval pipeline.</b>"]
        rows = []
        for index, post in enumerate(posts, 1):
            title = escape(post.get("title") or f"Draft {index}")
            image_state = (post.get("structured_content") or {}).get("image_generation_status", "UNAVAILABLE")
            image_label = "🖼 image ready" if image_state == "READY" else "🎨 image disabled or setup needed" if image_state == "UNAVAILABLE" else "⚠️ image unavailable"
            lines.append(f"{index}. {title} · revision {post.get('current_revision', 1)} · {image_label} · quality: {'review required' if (post.get('quality_review') or {}).get('blocked') else 'ready for review'}")
            rows.append([_button(f"Open draft {index}", f"mkt:post:{post['id']}")])
        rows.append(_back())
        await _present(update, "\n".join(lines), InlineKeyboardMarkup(rows))
    except Exception as exc:
        logger.warning("Content generation failed", extra={"error_type": type(exc).__name__})
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "The content provider or database could not complete the request. Check configuration and try again."
        await _present(update, escape(message), InlineKeyboardMarkup([_back()]), parse_mode="HTML")


def _objective_for(category: str) -> str:
    if category in {"polls_engagement", "student_questions"}:
        return "encourage discussion"
    if category == "service_promotion":
        return "generate qualified service inquiries"
    if category == "free_resources":
        return "build trust through useful resources"
    return "educate and build trust"


async def _show_posts(update: Update, context: ContextTypes.DEFAULT_TYPE, status: str, page: int) -> None:
    services = _services(context)
    rows_data = await services["content"].list_posts(status, page)
    title, icon = (
        ("Content Pipeline", "📝") if status == "PENDING_APPROVAL"
        else ("Scheduled Posts", "⏰") if status == "SCHEDULED"
        else ("Published Posts", "📣")
    )
    lines = [f"<b>{icon} {title} · Page {page + 1}</b>", "<i>Tap an item to open its details and actions.</i>"]
    rows: list[list[InlineKeyboardButton]] = []
    for post in rows_data:
        label = f"📝 {post.get('title', 'Untitled')[:36]} · {post.get('category', '')}"
        if post.get("scheduled_at"):
            label += " · " + str(post["scheduled_at"])[:16].replace("T", " ")
        rows.append([_button(label[:60], f"mkt:post:{post['id']}")])
    if not rows_data:
        lines.append("No posts in this section.")
    pages = []
    if page > 0:
        pages.append(_button(f"‹ Previous · {page}", f"mkt:list:{status}:{page - 1}"))
    if len(rows_data) == 8:
        pages.append(_button(f"Next · {page + 2} ›", f"mkt:list:{status}:{page + 1}"))
    if pages:
        rows.append(pages)
    rows.append(_back())
    await _present(update, "\n".join(lines), InlineKeyboardMarkup(rows))


async def _show_post(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID) -> None:
    services = _services(context)
    post = await services["content"].get_post(post_id)
    if not post:
        await _present(update, "This post no longer exists. Refresh the list from /admin.", InlineKeyboardMarkup([_back()]))
        return
    structured = None
    try:
        structured = StructuredContent.model_validate(post["structured_content"])
        previews = format_content(structured.model_dump(mode="json"), max_length=3000)
    except Exception:
        previews = [escape(str(post.get("rendered_content", ""))[:2500])]
    quality = post.get("quality_review") or {}
    scheduled_job = None
    lines = [
        f"Status: {escape(post.get('status', 'UNKNOWN'))} · revision {post.get('current_revision', 1)}",
        f"Category: {escape(post.get('category', ''))} · objective: {escape(post.get('objective', ''))}",
    ]
    image_status = structured.image_generation_status if structured else "UNAVAILABLE"
    lines.append("🖼 Image: ready" if image_status == "READY" else "🎨 Image: disabled or setup needed" if image_status == "UNAVAILABLE" else "⚠️ Image generation failed; the text draft is still available")
    if post.get("status") == "SCHEDULED" and post.get("scheduled_at"):
        lines.append(f"Scheduled for: {escape(str(post['scheduled_at'])[:16].replace('T', ' '))}")
        try:
            scheduled_job = await services["content"].scheduled_job(post_id)
            if scheduled_job and scheduled_job.get("scheduler_backend") == "TELEGRAM":
                lines.append("Delivery: Telegram's native scheduled-message queue; bot accounts cannot cancel this queue.")
                if not scheduled_job.get("telegram_scheduled_message_ids"):
                    lines.append("Schedule check needed: Telegram's response was uncertain. Contact an administrator before retrying.")
                try:
                    when = datetime.fromisoformat(str(post.get("scheduled_at", "")).replace("Z", "+00:00"))
                    if when.astimezone(timezone.utc) <= datetime.now(timezone.utc):
                        lines.append("The scheduled time has passed. Check the channel before confirming its delivery below.")
                except ValueError:
                    pass
        except Exception:
            pass
    if quality.get("blocking_issues"):
        lines.append("<b>Review blocks approval:</b> " + escape("; ".join(quality["blocking_issues"])))
    elif quality.get("warnings"):
        lines.append("Review: " + escape("; ".join(quality["warnings"])))
    body = "\n".join(lines) + "\n\n" + previews[0]
    if len(previews) > 1:
        body += "\n\n<i>Continued in the following message.</i>"
    status = post.get("status")
    rows: list[list[InlineKeyboardButton]] = []
    rows.append([_button("🇪🇹 Create Amharic version", f"mkt:amharic:{post_id}")])
    if status == "PENDING_APPROVAL":
        rows.append([_button("Approve", f"mkt:post_action:{post_id}:approve"), _button("Reject", f"mkt:post_action:{post_id}:reject")])
        rows.append([_button("Request changes", f"mkt:post_action:{post_id}:request"), _button("Regenerate", f"mkt:post_action:{post_id}:regenerate")])
        rows.append([_button("Edit draft", f"mkt:post_action:{post_id}:edit")])
    elif status == "REVISION_REQUESTED" or status == "REJECTED":
        rows.append([_button("Revise with feedback", f"mkt:post_action:{post_id}:revise"), _button("Edit draft", f"mkt:post_action:{post_id}:edit")])
    elif status == "APPROVED":
        rows.append([_button("Schedule", f"mkt:post_action:{post_id}:schedule"), _button("Publish now", f"mkt:post_action:{post_id}:publish")])
        rows.append([_button("Edit draft", f"mkt:post_action:{post_id}:edit")])
    elif status == "SCHEDULED":
        if scheduled_job and scheduled_job.get("scheduler_backend") == "TELEGRAM":
            try:
                scheduled_at = datetime.fromisoformat(str(post.get("scheduled_at", "")).replace("Z", "+00:00"))
                is_due = scheduled_at.astimezone(timezone.utc) <= datetime.now(timezone.utc)
            except ValueError:
                is_due = False
            if is_due:
                rows.append([_button("Confirm published", f"mkt:nr:{post_id}:Y")])
                rows.append([_button("Not published · reopen", f"mkt:nr:{post_id}:N")])
        else:
            rows.append([_button("Cancel schedule", f"mkt:post_action:{post_id}:cancel")])
    elif status == "RECONCILIATION_REQUIRED":
        rows.append([_button("Confirm published", f"mkt:resolve:{post_id}:CONFIRMED_PUBLISHED")])
        rows.append([_button("Confirm not published", f"mkt:resolve:{post_id}:CONFIRMED_NOT_PUBLISHED")])
        rows.append([_button("Cancel uncertain post", f"mkt:resolve:{post_id}:CANCEL")])
    elif status == "FAILED":
        rows.append([_button("Mark corrected and return to Approved", f"mkt:post_action:{post_id}:recover")])
    rows.append([_button("Revision history", f"mkt:history:{post_id}"), _button("Back to pipeline", "mkt:pipeline:0")])
    await _present(update, body, InlineKeyboardMarkup(rows))
    image_file_id = (post.get("structured_content") or {}).get("image_file_id")
    if image_file_id and update.effective_chat:
        try:
            await context.bot.send_photo(
                chat_id=update.effective_chat.id,
                photo=image_file_id,
                caption="🖼 <b>Post image preview</b>",
                parse_mode="HTML",
            )
        except Exception as exc:
            logger.warning("Post image preview could not be sent", extra={"error_type": type(exc).__name__})
    for continuation in previews[1:]:
        if update.callback_query and update.callback_query.message:
            await update.callback_query.message.reply_text(continuation, parse_mode="HTML", disable_web_page_preview=True)
        elif update.effective_message:
            await update.effective_message.reply_text(continuation, parse_mode="HTML", disable_web_page_preview=True)


async def _create_amharic_post(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID) -> None:
    services = _services(context)
    source = await services["content"].get_post(post_id)
    if not source:
        await _present(update, "This post no longer exists.", InlineKeyboardMarkup([_back()]))
        return
    await _present(update, "Creating a separate Amharic draft for review…", InlineKeyboardMarkup([_back()]))
    try:
        draft = await create_amharic_version(services["generator"], services["content"], source, _admin_id(update))
        await _show_post(update, context, UUID(draft["id"]))
    except Exception as exc:
        logger.warning("Amharic post generation failed", extra={"error_type": type(exc).__name__})
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "The Amharic draft could not be created. Check the AI and database configuration."
        await _present(update, escape(message), InlineKeyboardMarkup([[_button("Open source post", f"mkt:post:{post_id}")], _back()]))


async def _schedule_calendar(
    update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID,
    year: int | None = None, month: int | None = None,
) -> None:
    services = _services(context)
    strategy = await services["settings"].active_strategy()
    timezone_name = (strategy or {}).get("default_timezone") or services["config"].default_timezone
    zone = ZoneInfo(timezone_name)
    today = datetime.now(zone).date()
    year, month = year or today.year, month or today.month
    if not 1 <= month <= 12 or date(year, month, 1) < date(today.year, today.month, 1):
        year, month = today.year, today.month
    first_weekday, days_in_month = month_calendar.monthrange(year, month)
    rows: list[list[InlineKeyboardButton]] = []
    navigation = []
    if (year, month) > (today.year, today.month):
        previous = date(year, month, 1).replace(day=1)
        previous = date(previous.year - (previous.month == 1), 12 if previous.month == 1 else previous.month - 1, 1)
        navigation.append(_button("‹", f"mkt:sc:{post_id}:{previous.year:04d}{previous.month:02d}"))
    navigation.append(_button(date(year, month, 1).strftime("%B %Y"), "mkt:snoop"))
    next_month = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    navigation.append(_button("›", f"mkt:sc:{post_id}:{next_month.year:04d}{next_month.month:02d}"))
    rows.append(navigation)

    week: list[InlineKeyboardButton] = []
    for _ in range(first_weekday):
        week.append(_button("·", "mkt:snoop"))
    for day in range(1, days_in_month + 1):
        selected = date(year, month, day)
        callback = "mkt:snoop" if selected < today else f"mkt:sd:{post_id}:{selected:%Y%m%d}"
        week.append(_button(f"{day:02d}", callback))
        if len(week) == 7:
            rows.append(week)
            week = []
    if week:
        week.extend(_button("·", "mkt:snoop") for _ in range(7 - len(week)))
        rows.append(week)
    rows.append([_button("Cancel", f"mkt:post:{post_id}")])
    text = f"<b>Choose a publication date</b>\n{escape(timezone_name)} · Monday to Sunday\n<code>Mo Tu We Th Fr Sa Su</code>"
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _schedule_times(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID, selected: date) -> None:
    services = _services(context)
    strategy = await services["settings"].active_strategy()
    timezone_name = (strategy or {}).get("default_timezone") or services["config"].default_timezone
    zone = ZoneInfo(timezone_name)
    now = datetime.now(zone)
    options = [time(9), time(12), time(15), time(18), time(21)]
    rows: list[list[InlineKeyboardButton]] = []
    available = [option for option in options if datetime.combine(selected, option, zone) > now]
    for index in range(0, len(available), 2):
        rows.append([
            _button(option.strftime("%H:%M"), f"mkt:st:{post_id}:{selected:%Y%m%d}:{option:%H%M}")
            for option in available[index:index + 2]
        ])
    rows.append([_button("Enter another time", f"mkt:sct:{post_id}:{selected:%Y%m%d}")])
    rows.append([_button("Choose another date", f"mkt:sc:{post_id}:{selected:%Y%m}")])
    text = f"<b>Choose a time</b>\n{selected:%A, %B %d, %Y}\nTimezone: {escape(timezone_name)}"
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _save_scheduled_post(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID, scheduled_at: datetime) -> None:
    services = _services(context)
    post = await services["content"].get_post(post_id)
    if not post or post.get("status") != "APPROVED":
        await _present(update, "Only approved posts can be scheduled.", InlineKeyboardMarkup([_back()]))
        return
    try:
        result = await schedule_post(
            services["config"], services["content"], context.bot, post, scheduled_at, _admin_id(update),
            worker_available=bool(getattr(services.get("worker"), "running", False)),
        )
        await services["settings"].audit(
            _admin_id(update), "content_post_scheduled", "content_post", str(post_id),
            metadata={"backend": result.get("scheduler_backend", "WORKER"), "scheduled_at": scheduled_at.isoformat()},
        )
        if result.get("scheduler_backend") == "TELEGRAM":
            message = f"✅ Telegram scheduled this post for {scheduled_at.strftime('%Y-%m-%d %H:%M %Z')}. It will publish without Vercel Cron. Telegram does not let bots cancel native schedules; after the time, check the channel and confirm delivery here."
        else:
            message = f"✅ Post queued for {scheduled_at.strftime('%Y-%m-%d %H:%M %Z')} using the database worker."
        await _present(update, message, InlineKeyboardMarkup([[_button("Open scheduled post", f"mkt:post:{post_id}")], _back()]))
    except Exception as exc:
        logger.warning("Unable to schedule content post", extra={"error_type": type(exc).__name__})
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "The post could not be scheduled. Check Telegram API credentials and the publishing channel."
        await _present(update, escape(message), InlineKeyboardMarkup([[_button("Open post", f"mkt:post:{post_id}")], _back()]))


async def _post_action(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID, action: str) -> None:
    services = _services(context)
    admin_id = _admin_id(update)
    post = await services["content"].get_post(post_id)
    if not post:
        await _present(update, "This post no longer exists.", InlineKeyboardMarkup([_back()]))
        return
    status = post.get("status")
    if action == "approve":
        review = post.get("quality_review") or {}
        if review.get("blocked"):
            await _present(update, "Resolve the review issues through an edit or revision before approval.", InlineKeyboardMarkup([[_button("Open draft", f"mkt:post:{post_id}")], _back()]))
            return
        await services["content"].transition(post_id, "PENDING_APPROVAL", "APPROVED", admin_id)
        await _present(update, "Post approved. You can schedule it or publish it now.", InlineKeyboardMarkup([[_button("Open approved post", f"mkt:post:{post_id}")], _back()]))
    elif action == "reject":
        await services["content"].transition(post_id, "PENDING_APPROVAL", "REJECTED", admin_id)
        await _present(update, "Post rejected. You can regenerate or revise it from the post screen.", InlineKeyboardMarkup([[_button("Open post", f"mkt:post:{post_id}")], _back()]))
    elif action in {"request", "revise", "regenerate"}:
        if action == "request":
            await services["content"].transition(post_id, "PENDING_APPROVAL", "REVISION_REQUESTED", admin_id)
        context.user_data["pending_action"] = {"kind": "revision_feedback", "post_id": str(post_id), "regenerate": action == "regenerate"}
        prompt = "Send your revision feedback. The original post purpose will be preserved." if action != "regenerate" else "Send any direction for a fresh alternative, or reply with ‘new angle’ for a clean regeneration."
        await _present(update, prompt, InlineKeyboardMarkup([_back()]), parse_mode=None)
    elif action == "edit":
        if status not in {"PENDING_APPROVAL", "REVISION_REQUESTED", "REJECTED", "APPROVED"}:
            await _present(update, "This post cannot be edited in its current state.", InlineKeyboardMarkup([_back()]))
            return
        context.user_data["pending_action"] = {"kind": "manual_edit", "post_id": str(post_id)}
        await _present(update, "Send the complete replacement post body. The title, category, hook, and call to action will remain; a new revision will be saved for approval.", InlineKeyboardMarkup([_back()]), parse_mode=None)
    elif action in {"schedule", "publish"}:
        if status != "APPROVED":
            await _present(update, "Only approved posts can be scheduled.", InlineKeyboardMarkup([_back()]))
            return
        if action == "publish":
            try:
                worker = services.get("worker") or PublishingWorker(services["config"], services["content"], context.bot)
                published = await worker.publish_now(post_id, admin_id)
                await services["settings"].audit(admin_id, "publish_now_requested", "content_post", str(post_id))
                status = (published or {}).get("status")
                if status == "PUBLISHED":
                    message = "✅ Published to the Telegram channel."
                elif status == "FAILED":
                    latest = await services["content"].latest_publication(post_id)
                    message = "Telegram could not publish this post. " + str((latest or {}).get("error_message") or "Open System Status to review the failure.")
                elif status == "RECONCILIATION_REQUIRED":
                    message = "Telegram's response was uncertain. Check the channel, then resolve this post under Reconciliation before retrying."
                else:
                    message = "Publish request was queued, but Telegram has not confirmed delivery yet. Open the post or System Status to check its state."
                await _present(update, escape(message), InlineKeyboardMarkup([[_button("Open post", f"mkt:post:{post_id}")], _back()]))
            except Exception as exc:
                logger.warning("Unable to queue immediate post", extra={"error_type": type(exc).__name__})
                await _present(update, escape(str(exc)) if isinstance(exc, ValueError) else "The post could not be queued. Check the channel configuration and database.", InlineKeyboardMarkup([_back()]))
        else:
            await _schedule_calendar(update, context, post_id)
    elif action == "cancel":
        await cancel_post_schedule(services["content"], post_id, admin_id)
        await _present(update, "Scheduled post cancelled and returned to Approved.", InlineKeyboardMarkup([[_button("Open post", f"mkt:post:{post_id}")], _back()]))
    elif action == "recover":
        if status != "FAILED":
            await _present(update, "This post is no longer in a failed state.", InlineKeyboardMarkup([_back()]))
            return
        await services["content"].recover_failed_publication(post_id, admin_id)
        await _present(update, "Returned to Approved. Correct the reported channel, permission, or formatting issue before scheduling again.", InlineKeyboardMarkup([[_button("Open approved post", f"mkt:post:{post_id}")], _back()]))


async def _show_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0) -> None:
    services = _services(context)
    slots = await services["content"].calendar_slots(page)
    rows = []
    for slot in slots:
        label = f"{slot.get('planned_date')} {str(slot.get('planned_time', ''))[:5]} · {slot.get('category')} · {slot.get('status')}"
        rows.append([_button(label[:60], f"mkt:calendar_slot:{slot['id']}")])
    rows.append([_button("Propose next week with AI", "mkt:calendar_propose"), _button("Add a calendar slot", "mkt:calendar_add")])
    nav = []
    if page:
        nav.append(_button("‹ Previous", f"mkt:calendar:{page-1}"))
    if len(slots) == 8:
        nav.append(_button("Next ›", f"mkt:calendar:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append(_back())
    page_label = f"Page {page + 1} · {len(slots)} slots shown"
    await _present(update, f"<b>🗓 Content Calendar</b>\n<i>{page_label}</i>\n\nAI proposals stay inactive until you approve them. Calendar slots never publish content automatically.", InlineKeyboardMarkup(rows))


async def _calendar_slot(update: Update, context: ContextTypes.DEFAULT_TYPE, slot_id: UUID) -> None:
    services = _services(context)
    slot = await services["content"].get_calendar_slot(slot_id)
    if not slot:
        await _present(update, "Calendar slot not found.", InlineKeyboardMarkup([_back()]))
        return
    text = f"<b>{escape(slot.get('topic', 'Untitled topic'))}</b>\n{escape(str(slot.get('planned_date')))} {escape(str(slot.get('planned_time'))[:5])} {escape(slot.get('timezone', ''))}\nCategory: {escape(slot.get('category', ''))} · objective: {escape(slot.get('objective', ''))}\nStatus: {escape(slot.get('status', ''))}"
    rows = []
    if slot.get("status") == "PROPOSED":
        rows.append([_button("Approve slot", f"mkt:calendar_action:{slot_id}:approve")])
    elif slot.get("status") == "APPROVED":
        rows.append([_button("Generate post for this slot", f"mkt:calendar_action:{slot_id}:generate")])
    if slot.get("status") in {"PROPOSED", "APPROVED"}:
        rows.append([_button("Edit slot", f"mkt:calendar_action:{slot_id}:edit")])
        rows.append([_button("Cancel slot", f"mkt:calendar_action:{slot_id}:cancel")])
    rows.append(_back())
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _calendar_action(update: Update, context: ContextTypes.DEFAULT_TYPE, slot_id: UUID, action: str) -> None:
    services = _services(context)
    slot = await services["content"].get_calendar_slot(slot_id)
    if not slot:
        await _present(update, "Calendar slot no longer exists.", InlineKeyboardMarkup([_back()]))
        return
    if action == "approve":
        updated = await services["content"].set_calendar_status(slot_id, "PROPOSED", "APPROVED", _admin_id(update))
        await _present(update, "Calendar slot approved. It will not generate or publish a post until you request it.", InlineKeyboardMarkup([[_button("Open slot", f"mkt:calendar_slot:{slot_id}")], _back()]))
    elif action == "cancel":
        await services["content"].set_calendar_status(slot_id, slot["status"], "CANCELLED", _admin_id(update))
        await _present(update, "Calendar slot cancelled.", InlineKeyboardMarkup([_back()]))
    elif action == "generate":
        await _generate_posts(update, context, slot["category"], 1, slot["topic"], slot)
    elif action == "edit":
        context.user_data["pending_action"] = {
            "kind": "calendar_edit", "slot_id": str(slot_id),
            "timezone": slot.get("timezone") or _services(context)["config"].default_timezone,
        }
        await _present(
            update,
            "Send the updated slot as: YYYY-MM-DD HH:MM | category_key | objective | topic",
            InlineKeyboardMarkup([_back()]), parse_mode=None,
        )


async def _propose_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _present(update, "Preparing a proposed calendar for next week…", InlineKeyboardMarkup([_back()]))
    try:
        rows = await _services(context)["calendar"].propose_next_week(_admin_id(update))
        if not rows:
            await _present(update, "The model returned no calendar slots. Try again.", InlineKeyboardMarkup([_back()]))
            return
        await _present(update, f"Added {len(rows)} proposed calendar slots. Review each one and approve it before generating any posts.", InlineKeyboardMarkup([[_button("Review calendar", "mkt:calendar:0")], _back()]))
    except Exception as exc:
        logger.warning("Calendar proposal failed", extra={"error_type": type(exc).__name__})
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "The calendar could not be generated. Check provider configuration and try again."
        await _present(update, escape(message), InlineKeyboardMarkup([_back()]))


async def _show_strategy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    strategy = await _services(context)["settings"].active_strategy()
    if not strategy:
        await _present(update, "No active strategy. Apply the Supabase migration and reopen this page.", InlineKeyboardMarkup([_back()]))
        return
    objectives = strategy.get("marketing_objectives") or []
    services = strategy.get("available_services") or []
    text = (
        "<b>🎯 Approved Marketing Strategy</b>\n"
        f"\n<b>🏢 Brand</b>\n{escape(strategy.get('business_description', ''))}\n"
        f"\n<b>👥 Audience</b>\n{escape(strategy.get('target_audience', ''))}\n"
        f"\n<b>🗣 Voice</b>\n{escape(strategy.get('brand_voice', ''))}\n"
        f"\n<b>📍 Market</b>\n{escape(strategy.get('geographic_market', ''))}\n"
        f"\n<b>✨ Services</b>\n{escape(', '.join(services) if isinstance(services, list) else str(services))}\n"
        f"\n<b>📌 Objectives</b>\n{escape(', '.join(objectives) if isinstance(objectives, list) else str(objectives))}\n"
        f"\n<b>🕒 Schedule</b>\n{escape(strategy.get('default_timezone', ''))} · {escape(strategy.get('posting_frequency', ''))}\n"
        f"Promotion limit: {escape(strategy.get('promotional_content_limit', ''))}"
    )
    await _present(update, text, InlineKeyboardMarkup([[_button("Edit strategy settings", "mkt:strategy_edit")], _back()]))


async def _strategy_fields(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = [
        [_button("Business description", "mkt:strategy_field:business_description"), _button("Target audience", "mkt:strategy_field:target_audience")],
        [_button("Brand voice", "mkt:strategy_field:brand_voice"), _button("Geographic market", "mkt:strategy_field:geographic_market")],
        [_button("Channel description", "mkt:strategy_field:channel_description"), _button("Timezone", "mkt:strategy_field:default_timezone")],
        [_button("Posting frequency", "mkt:strategy_field:posting_frequency"), _button("Preferred times", "mkt:strategy_field:preferred_posting_times")],
        [_button("Available services", "mkt:strategy_field:available_services"), _button("Marketing objectives", "mkt:strategy_field:marketing_objectives")],
        [_button("Languages", "mkt:strategy_field:language_preferences"), _button("Content categories", "mkt:strategy_field:content_categories")],
        [_button("Approved calls to action", "mkt:strategy_field:approved_ctas"), _button("Contact details", "mkt:strategy_field:approved_contact_details")],
        [_button("Prohibited claims", "mkt:strategy_field:prohibited_claims"), _button("Promotion limit", "mkt:strategy_field:promotional_content_limit")],
        [_button("Content and safety rules", "mkt:strategy_field:content_rules")],
        _back(),
    ]
    await _present(update, "Choose one approved strategy field to edit. Separate list items with semicolons.", InlineKeyboardMarkup(rows))


async def _show_analytics(update: Update, context: ContextTypes.DEFAULT_TYPE, period: str | None = None) -> None:
    if not period:
        rows = [
            [_button("Today's Summary", "mkt:analytics:today"), _button("Weekly Report", "mkt:analytics:weekly")],
            [_button("Monthly Report", "mkt:analytics:monthly")],
            [_button("Content Pipeline Statistics", "mkt:analytics:weekly"), _button("Publishing Reliability", "mkt:analytics:weekly")],
            [_button("AI Usage and Cost", "mkt:analytics:monthly"), _button("Top Content Categories", "mkt:analytics:monthly")],
            _back(),
        ]
        await _present(update, "<b>📊 Analytics &amp; Reports</b>\n<i>Choose a reporting view</i>\n\nReports use recorded database values. Channel views and impressions are not inferred.", InlineKeyboardMarkup(rows))
        return
    strategy = await _services(context)["settings"].active_strategy()
    zone = ZoneInfo((strategy or {}).get("default_timezone") or _services(context)["config"].default_timezone)
    start, end, title = period_range(period, datetime.now(zone))
    report = await _services(context)["analytics"].report(start, end)
    await _present(update, format_analytics_report(title, report), InlineKeyboardMarkup([_back()]))


async def _show_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    services = _services(context)
    config = services["config"]
    active = await services["settings"].active_provider()
    counts = await services["content"].publication_status_counts()
    last_published = await services["content"].latest_published_at()
    worker = services.get("worker")
    scheduler = "Running" if worker and worker.running else "Not running"
    last_poll = worker.last_poll_at.isoformat() if worker and worker.last_poll_at else "not polled yet"
    channel = "Configured" if config.telegram_channel_id.strip() else "Not configured"
    configured = "Configured" if services["registry"].is_configured(active["active_provider"]) else "Not configured"
    try:
        await services["content"].recent_summaries(1)
        database = "Connected"
    except Exception:
        database = "Unavailable"
    lines = [
        "<b>🩺 System Status</b>",
        f"\n<b>🗄 Core services</b>\nDatabase: {database}",
        f"\n<b>🤖 AI &amp; publishing</b>\nActive provider: {escape(active['active_provider'])} / <code>{escape(active['active_model_id'])}</code> ({configured})",
        f"Scheduler: {scheduler} · last poll {escape(last_poll)}",
        f"\n<b>⏱ Scheduling connections</b>\nVercel trigger: {'configured' if services['config'].cron_secret.get_secret_value() else 'missing CRON_SECRET'}",
        f"cron-job.org key: {'configured' if config.cron_job_org_api_key.get_secret_value() else 'missing CRON_JOB_ORG_API_KEY'}",
        f"Telegram native scheduling: {'configured' if config.telegram_mtproto_configured else 'needs TELEGRAM_API_ID and TELEGRAM_API_HASH'}",
        f"\n<b>📡 Channel</b>\nConnection: {channel}",
        f"Last successful publication: {escape(str(last_published or 'none recorded'))}",
        "\n<b>📋 Queue</b>\n" + ", ".join(f"{escape(key.lower())} {value}" for key, value in sorted(counts.items())) if counts else "\n<b>📋 Queue</b>\nNo jobs recorded",
    ]
    if worker and worker.last_error:
        lines.append(f"Recent worker error: {escape(worker.last_error)}")
    referral_worker = services.get("referral_worker")
    lines.append(f"Referral lifecycle: {'Running' if referral_worker else 'Migration not detected'}")
    if referral_worker and referral_worker.last_error:
        lines.append(f"Recent referral worker error: {escape(referral_worker.last_error)}")
    rows = [[_button("Connect cron-job.org scheduler", "mkt:cronjob")], [_button("Test Channel Connection", "mkt:test_channel")], [_button("Review uncertain publications", "mkt:reconciliation:0")], [_button("Review failed publications", "mkt:failed:0")], _back()]
    await _present(update, "\n".join(lines), InlineKeyboardMarkup(rows))


async def _configure_cron_job_org(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _present(update, "⏳ Connecting cron-job.org to the protected worker endpoint…", InlineKeyboardMarkup([_back()]), parse_mode=None)
    try:
        from app.publishing.cron_job_org import ensure_cron_job

        result = await ensure_cron_job(_services(context)["config"])
        verb = "Created" if result["action"] == "created" else "Updated"
        text = (
            f"✅ <b>External scheduler connected</b>\n\n"
            f"{verb} job <code>{result['job_id']}</code>\n"
            f"Schedule: every minute (UTC)\n"
            f"Target: <code>{escape(result['url'])}</code>\n\n"
            "The worker endpoint is protected with its bearer secret."
        )
    except Exception as exc:
        logger.warning("cron-job.org setup failed", extra={"error_type": type(exc).__name__})
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Could not configure cron-job.org. Check System Status and try again."
        text = f"<b>Scheduler setup needs attention</b>\n{escape(message)}"
    await _present(update, text, InlineKeyboardMarkup([[_button("System Status", "mkt:status")], _back()]))


async def _test_channel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    services = _services(context)
    destination = services["config"].telegram_channel_id.strip()
    if not destination:
        await _present(update, "TELEGRAM_CHANNEL_ID is not configured in the runtime environment.", InlineKeyboardMarkup([_back()]))
        return
    try:
        chat = await context.bot.get_chat(destination)
        bot_user = await context.bot.get_me()
        member = await context.bot.get_chat_member(destination, bot_user.id)
        if chat.type != "channel" or member.status not in {"administrator", "creator"} or (member.status == "administrator" and not getattr(member, "can_post_messages", False)):
            raise ValueError("The bot must be an administrator in the channel with permission to post.")
        await services["settings"].audit(_admin_id(update), "telegram_channel_test_succeeded", "telegram_channel", destination)
        await _present(update, f"Channel connection succeeded for <code>{escape(destination)}</code>. The bot is an administrator and can post.", InlineKeyboardMarkup([_back()]))
    except ValueError as exc:
        await _present(update, escape(str(exc)), InlineKeyboardMarkup([_back()]))
    except TelegramError as exc:
        logger.info("Telegram channel connection check failed", extra={"error_type": type(exc).__name__})
        await services["settings"].audit(_admin_id(update), "telegram_channel_test_failed", "telegram_channel", destination, metadata={"error_type": type(exc).__name__})
        await _present(update, "The channel connection check failed. Confirm the channel ID or username and add the bot as an administrator with permission to post.", InlineKeyboardMarkup([_back()]))


async def _show_history(update: Update, context: ContextTypes.DEFAULT_TYPE, post_id: UUID, page: int = 0) -> None:
    page_size = 8
    revision_page = await _services(context)["content"].revisions(post_id, page, page_size)
    revisions = revision_page[:page_size]
    lines = [f"<b>🕘 REVISION HISTORY · PAGE {page + 1}</b>"]
    for row in revisions:
        reason = escape(str(row.get("revision_reason") or "Initial draft")[:100])
        lines.append(f"🔹 <b>Revision {row.get('revision_number')}</b> · {reason} · {escape(str(row.get('created_at', ''))[:16])}")
    if not revisions:
        lines.append("No revisions were found.")
    rows: list[list[InlineKeyboardButton]] = []
    navigation = []
    if page > 0:
        navigation.append(_button("‹ Previous", f"mkt:history:{post_id}:{page - 1}"))
    if len(revision_page) > page_size:
        navigation.append(_button("Next ›", f"mkt:history:{post_id}:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.extend([[_button("↩️ Back to Post", f"mkt:post:{post_id}")], _back()])
    await _present(update, "\n".join(lines), InlineKeyboardMarkup(rows))


async def _show_reconciliation(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0) -> None:
    posts = await _services(context)["content"].reconciliation_posts(page)
    rows = [[_button(f"🔎 {post.get('title', 'Untitled')[:42]} · check", f"mkt:post:{post['id']}")] for post in posts]
    navigation = []
    if page:
        navigation.append(_button("‹ Previous", f"mkt:reconciliation:{page-1}"))
    if len(posts) == 8:
        navigation.append(_button("Next ›", f"mkt:reconciliation:{page+1}"))
    if navigation:
        rows.append(navigation)
    rows.append(_back())
    text = f"<b>🔎 PUBLICATION CHECK · PAGE {page + 1}</b>\nCheck the channel manually before choosing an outcome. Uncertain sends are not automatically retried."
    if not posts:
        text += "\nNo jobs need reconciliation."
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _show_failed_posts(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0) -> None:
    posts = await _services(context)["content"].failed_posts(page)
    rows = [[_button(f"⚠️ {post.get('title', 'Untitled')[:42]} · review", f"mkt:post:{post['id']}")] for post in posts]
    navigation = []
    if page:
        navigation.append(_button("‹ Previous", f"mkt:failed:{page-1}"))
    if len(posts) == 8:
        navigation.append(_button("Next ›", f"mkt:failed:{page+1}"))
    if navigation:
        rows.append(navigation)
    rows.append(_back())
    text = f"<b>⚠️ FAILED PUBLICATIONS · PAGE {page + 1}</b>\nRead the failure, fix its cause, then return the post to Approved before scheduling again."
    if not posts:
        text += "\nNo failed posts."
    await _present(update, text, InlineKeyboardMarkup(rows))


async def _handle_customer_dashboard_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    kind = context.user_data.get("customer_dashboard_pending")
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if kind not in {"writing_request", "support_request"} or not message or not user:
        return False
    if not chat or chat.type != "private":
        return False
    text = (message.text or "").strip()
    if not 2 <= len(text) <= 1500:
        await reply_localized(message, "Please send one message between 2 and 1,500 characters, or cancel from the menu.", user.id)
        return True

    config = _services(context)["config"]
    display_name = " ".join((user.full_name or user.first_name or "Telegram user").split())[:100]
    username = f"@{user.username}" if user.username else "not set"
    request_label = "Writing request" if kind == "writing_request" else "Support request"
    notification = f"{request_label}\nFrom: {display_name} ({username})\nTelegram user ID: {user.id}\n\n{text}"
    sent = 0
    for admin_id in config.admin_ids:
        try:
            await context.bot.send_message(chat_id=admin_id, text=notification, disable_web_page_preview=True)
            sent += 1
        except TelegramError as exc:
            logger.info("Customer dashboard request could not be delivered to an administrator", extra={"error_type": type(exc).__name__})
    context.user_data.pop("customer_dashboard_pending", None)
    if sent:
        confirmation = "Your writing request was sent to the team. They will follow up in this chat." if kind == "writing_request" else "Your support question was sent to the team. They will follow up in this chat."
    else:
        confirmation = "The team could not be reached right now. Please try again later from Help & Support."
    await reply_localized(message, confirmation, user.id, reply_markup=await _customer_dashboard_keyboard_for(context, user.id), disable_web_page_preview=True)
    return True


async def _collect_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from app.telegram.referral_handlers import handle_pending_referral_text
    from app.crm.telegram import crm_text_input
    from app.wallet.telegram import wallet_admin_text_input, wallet_text_input
    from app.academic_projects.telegram import project_text_input

    if await wallet_admin_text_input(update, context):
        return
    if await wallet_text_input(update, context):
        return
    if await project_text_input(update, context):
        return
    if await _handle_customer_dashboard_input(update, context):
        return
    if await handle_pending_referral_text(update, context):
        return
    if await crm_text_input(update, context):
        return
    if not await require_admin(update, _services(context)["config"].admin_ids):
        return
    action = context.user_data.get("pending_action")
    if not action or not update.effective_message:
        return
    value = (update.effective_message.text or "").strip()
    kind = action.get("kind")
    admin_id = _admin_id(update)
    services = _services(context)
    try:
        if kind == "generate_topic":
            if len(value) < 2 or len(value) > 300:
                await update.effective_message.reply_text("Enter a topic between 2 and 300 characters.")
                return
            context.user_data.pop("pending_action", None)
            await _generate_posts(update, context, action["category"], int(action["alternatives"]), value, language=action.get("language"))
        elif kind == "revision_feedback":
            if action.get("regenerate") and value.casefold() in {"new angle", "regenerate", "skip"}:
                value = "Create a fresh alternative using a substantially different hook, structure, and examples while preserving the original purpose."
            if len(value) < 2 or len(value) > 2000:
                await update.effective_message.reply_text("Enter revision feedback between 2 and 2,000 characters.")
                return
            context.user_data.pop("pending_action", None)
            post = await services["content"].get_post(UUID(action["post_id"]))
            if not post:
                await update.effective_message.reply_text("The post no longer exists.")
                return
            await update.effective_message.reply_text("Revising the draft…")
            revised = await services["generator"].revise(post, value, admin_id)
            await _show_post(update, context, UUID(revised["id"]))
        elif kind == "manual_edit":
            if len(value) < 20 or len(value) > 12000:
                await update.effective_message.reply_text("The replacement body must be between 20 and 12,000 characters.")
                return
            context.user_data.pop("pending_action", None)
            post = await services["content"].get_post(UUID(action["post_id"]))
            if not post:
                await update.effective_message.reply_text("The post no longer exists.")
                return
            content = StructuredContent.model_validate(post["structured_content"])
            revised = content.model_copy(update={"body": value})
            revised = await services["generator"].prepare_media(revised)
            strategy = await services["settings"].active_strategy() or {}
            review = ContentReviewer().review(revised, strategy, await services["content"].recent_summaries())
            updated = await services["content"].save_revision(
                UUID(post["id"]), revised.model_dump(mode="json"),
                "\n\n---\n\n".join(format_content(revised.model_dump(mode="json"))),
                "Administrator manual edit", post.get("provider_key") or "gemini", post.get("model_id") or "manual",
                admin_id, review,
            )
            await services["settings"].audit(admin_id, "content_manually_edited", "content_post", post["id"])
            await _show_post(update, context, UUID(updated["id"]))
        elif kind == "schedule_datetime":
            try:
                scheduled = datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(action["timezone"]))
            except ValueError:
                await update.effective_message.reply_text("Use exactly YYYY-MM-DD HH:MM in the strategy timezone.")
                return
            if scheduled <= datetime.now(timezone.utc):
                await update.effective_message.reply_text("Choose a future time.")
                return
            context.user_data.pop("pending_action", None)
            await _save_scheduled_post(update, context, UUID(action["post_id"]), scheduled)
        elif kind == "schedule_custom_time":
            try:
                chosen_time = datetime.strptime(value, "%H:%M").time()
                chosen_date = date.fromisoformat(action["date"])
                zone = ZoneInfo(action["timezone"])
                scheduled = datetime.combine(chosen_date, chosen_time, zone)
            except (ValueError, KeyError):
                await update.effective_message.reply_text("Use HH:MM, for example 14:30.")
                return
            if scheduled <= datetime.now(timezone.utc):
                await update.effective_message.reply_text("Choose a future time.")
                return
            context.user_data.pop("pending_action", None)
            await _save_scheduled_post(update, context, UUID(action["post_id"]), scheduled)
        elif kind == "strategy_field":
            field = action["field"]
            if not 1 <= len(value) <= 2000:
                await update.effective_message.reply_text("Enter a value between 1 and 2,000 characters.")
                return
            if field in {"default_timezone"}:
                ZoneInfo(value)
            if field in {"available_services", "approved_ctas", "prohibited_claims", "marketing_objectives", "language_preferences", "content_categories", "approved_contact_details", "preferred_posting_times"}:
                value_to_save: Any = [item.strip() for item in value.split(";") if item.strip()]
            elif field == "content_rules":
                value_to_save = json.loads(value)
                if not isinstance(value_to_save, dict):
                    raise ValueError("Content and safety rules must be a JSON object.")
            else:
                value_to_save = value
            await services["settings"].update_strategy_field(field, value_to_save, admin_id)
            context.user_data.pop("pending_action", None)
            await update.effective_message.reply_text("Approved strategy updated.")
            await _show_strategy(update, context)
        elif kind == "calendar_topic":
            if not 2 <= len(value) <= 300:
                await update.effective_message.reply_text("Enter a topic between 2 and 300 characters.")
                return
            action["topic"] = value
            action["kind"] = "calendar_datetime"
            context.user_data["pending_action"] = action
            strategy = await services["settings"].active_strategy()
            zone = (strategy or {}).get("default_timezone") or services["config"].default_timezone
            action["timezone"] = zone
            await update.effective_message.reply_text(f"Now send YYYY-MM-DD HH:MM in {zone}.")
        elif kind == "calendar_datetime":
            try:
                planned = datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(action["timezone"]))
            except ValueError:
                await update.effective_message.reply_text("Use YYYY-MM-DD HH:MM in the strategy timezone.")
                return
            if planned <= datetime.now(ZoneInfo(action["timezone"])):
                await update.effective_message.reply_text("Choose a future calendar slot.")
                return
            strategy = await services["settings"].active_strategy()
            await services["content"].add_calendar_slot(
                planned, action["timezone"], "educational_tips", "educate and build trust",
                action["topic"], admin_id, (strategy or {}).get("id"),
            )
            context.user_data.pop("pending_action", None)
            await update.effective_message.reply_text("Calendar slot added as approved. Generating a post remains a separate action.")
        elif kind == "calendar_edit":
            parts = [part.strip() for part in value.split("|", 3)]
            if len(parts) != 4:
                await update.effective_message.reply_text("Use YYYY-MM-DD HH:MM | category_key | objective | topic.")
                return
            try:
                planned = datetime.strptime(parts[0], "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(action["timezone"]))
            except ValueError:
                await update.effective_message.reply_text("Use a valid date and time as YYYY-MM-DD HH:MM.")
                return
            if planned <= datetime.now(ZoneInfo(action["timezone"])):
                await update.effective_message.reply_text("Choose a future calendar slot.")
                return
            if parts[1] not in CATEGORIES or not parts[2] or not parts[3] or len(parts[3]) > 300:
                await update.effective_message.reply_text("Use an available category key and provide an objective and a topic under 300 characters.")
                return
            saved = await services["content"].update_calendar_slot(
                UUID(action["slot_id"]), planned, action["timezone"], parts[1], parts[2], parts[3], admin_id,
            )
            if not saved:
                await update.effective_message.reply_text("The calendar slot changed state and could not be edited.")
                return
            context.user_data.pop("pending_action", None)
            await update.effective_message.reply_text("Calendar slot updated.")
            await _calendar_slot(update, context, UUID(action["slot_id"]))
        else:
            context.user_data.pop("pending_action", None)
    except Exception as exc:
        logger.warning("Administrator text action failed", extra={"action": kind, "error_type": type(exc).__name__})
        if isinstance(exc, (ValueError, RuntimeError)):
            await update.effective_message.reply_text(str(exc))
        else:
            await update.effective_message.reply_text("The requested change could not be saved. Check the system status and try again.")


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config = _services(context)["config"]
    if not await require_admin(update, config.admin_ids):
        return
    query = update.callback_query
    if not query:
        return
    await query.answer()
    context.user_data.pop("pending_action", None)
    context.user_data.pop("wallet_admin_discount_pending", None)
    data = query.data or ""
    try:
        if data == "mkt:main":
            context.user_data.pop("pending_action", None)
            await _present(update, "<b>👑 ADMIN CONTROL CENTER</b>\n<i>Premium workspace · all operations in one place</i>\n\n━━━━━━━━━━━━━━\n<b>🧭 Select a department</b>", _main_keyboard())
        elif data == "mkt:manager":
            strategy = await _services(context)["settings"].active_strategy()
            await _present(update, f"<b>🧠 AI Marketing Manager</b>\n<i>Your premium content workspace</i>\n\n🎯 Strategy: <b>{escape((strategy or {}).get('name', 'not configured'))}</b>\n\nGenerate polished drafts, review them, then publish after approval and scheduling.", InlineKeyboardMarkup([[_button("✨ Generate New Post", "mkt:generate")], _back()]))
        elif data == "mkt:provider":
            await _show_provider_settings(update, context)
        elif data.startswith("mkt:provider:"):
            await _show_models(update, context, data.split(":", 2)[2])
        elif data.startswith("mkt:models:"):
            _, _, provider_key, page = data.split(":", 3)
            await _show_models(update, context, provider_key, max(0, int(page)))
        elif data.startswith("mkt:model:"):
            _, _, provider_key, model_id = data.split(":", 3)
            if provider_key not in PROVIDERS or not _services(context)["registry"].is_configured(provider_key):
                await _present(update, f"Configure {provider_key.upper()}_API_KEY before selecting this provider.", InlineKeyboardMarkup([_back()]))
                return
            model = await _services(context)["settings"].model(provider_key, model_id)
            if not model or model.get("availability_status") != "AVAILABLE":
                await _present(update, "That model is not enabled for content generation. Choose an available catalog entry.", InlineKeyboardMarkup([_back()]))
                return
            try:
                _services(context)["registry"].validate_model(provider_key, model)
            except ValueError as exc:
                await _present(update, escape(str(exc)), InlineKeyboardMarkup([_back()]))
                return
            await _services(context)["settings"].set_active_provider(provider_key, model_id, model["display_name"], _admin_id(update))
            await _present(update, f"Active AI model set to {escape(PROVIDERS[provider_key])} / {escape(model['display_name'])} (<code>{escape(model_id)}</code>). The API connection has not been tested.", InlineKeyboardMarkup([[_button("Test Current Configuration", "mkt:test")], _back()]))
        elif data == "mkt:test":
            await _test_provider(update, context)
        elif data == "mkt:view":
            await _view_provider(update, context)
        elif data == "mkt:generate":
            await _generate_menu(update, context)
        elif data == "mkt:generate_am":
            await _generate_amharic_menu(update, context)
        elif data.startswith("mkt:category:"):
            await _category_menu(update, context, data.split(":", 2)[2])
        elif data.startswith("mkt:category_am:"):
            await _category_menu(update, context, data.split(":", 2)[2], "Amharic (አማርኛ)")
        elif data.startswith("mkt:topic:"):
            _, _, category, alternatives = data.split(":", 3)
            await _begin_generation(update, context, category, int(alternatives), None)
        elif data.startswith("mkt:topic_am:"):
            _, _, category, alternatives = data.split(":", 3)
            await _begin_generation(update, context, category, int(alternatives), None, "Amharic (አማርኛ)")
        elif data.startswith("mkt:ai_topic:"):
            _, _, category, alternatives = data.split(":", 3)
            await _generate_posts(update, context, category, int(alternatives), None)
        elif data.startswith("mkt:ai_topic_am:"):
            _, _, category, alternatives = data.split(":", 3)
            await _generate_posts(update, context, category, int(alternatives), None, language="Amharic (አማርኛ)")
        elif data == "mkt:pipeline:0":
            await _show_posts(update, context, "PENDING_APPROVAL", 0)
        elif data.startswith("mkt:list:"):
            _, _, status, page = data.split(":", 3)
            await _show_posts(update, context, status, int(page))
        elif data.startswith("mkt:post:"):
            await _show_post(update, context, UUID(data.split(":", 2)[2]))
        elif data == "mkt:snoop":
            return
        elif data.startswith("mkt:sc:"):
            _, _, post_id, year_month = data.split(":", 3)
            await _schedule_calendar(update, context, UUID(post_id), int(year_month[:4]), int(year_month[4:]))
        elif data.startswith("mkt:sd:"):
            _, _, post_id, day = data.split(":", 3)
            await _schedule_times(update, context, UUID(post_id), datetime.strptime(day, "%Y%m%d").date())
        elif data.startswith("mkt:st:"):
            _, _, post_id, day, hhmm = data.split(":", 4)
            strategy = await _services(context)["settings"].active_strategy()
            timezone_name = (strategy or {}).get("default_timezone") or _services(context)["config"].default_timezone
            scheduled = datetime.combine(datetime.strptime(day, "%Y%m%d").date(), time(int(hhmm[:2]), int(hhmm[2:])), ZoneInfo(timezone_name))
            await _save_scheduled_post(update, context, UUID(post_id), scheduled)
        elif data.startswith("mkt:nr:"):
            _, _, post_id, outcome = data.split(":", 3)
            outcome = {"Y": "CONFIRMED_PUBLISHED", "N": "CONFIRMED_NOT_PUBLISHED"}.get(outcome, "")
            if not outcome:
                raise ValueError("Unknown Telegram schedule resolution.")
            result = await _services(context)["content"].resolve_telegram_schedule(UUID(post_id), outcome, _admin_id(update))
            if not result:
                await _present(update, "The Telegram schedule is no longer awaiting confirmation.", InlineKeyboardMarkup([[_button("Open post", f"mkt:post:{post_id}")], _back()]))
            else:
                await _show_post(update, context, UUID(post_id))
        elif data.startswith("mkt:sct:"):
            _, _, post_id, day = data.split(":", 3)
            strategy = await _services(context)["settings"].active_strategy()
            timezone_name = (strategy or {}).get("default_timezone") or _services(context)["config"].default_timezone
            context.user_data["pending_action"] = {
                "kind": "schedule_custom_time", "post_id": post_id,
                "date": datetime.strptime(day, "%Y%m%d").date().isoformat(), "timezone": timezone_name,
            }
            await _present(update, f"Send a time as HH:MM in {escape(timezone_name)}, for example 14:30.", InlineKeyboardMarkup([[_button("Choose another date", f"mkt:sc:{post_id}:{day[:6]}")], _back()]), parse_mode=None)
        elif data.startswith("mkt:amharic:"):
            await _create_amharic_post(update, context, UUID(data.split(":", 2)[2]))
        elif data.startswith("mkt:post_action:"):
            _, _, post_id, action = data.split(":", 3)
            await _post_action(update, context, UUID(post_id), action)
        elif data.startswith("mkt:history:"):
            parts = data.split(":", 3)
            await _show_history(update, context, UUID(parts[2]), int(parts[3]) if len(parts) > 3 else 0)
        elif data.startswith("mkt:reconciliation:"):
            await _show_reconciliation(update, context, int(data.split(":", 2)[2]))
        elif data.startswith("mkt:failed:"):
            await _show_failed_posts(update, context, int(data.split(":", 2)[2]))
        elif data.startswith("mkt:resolve:"):
            _, _, post_id, resolution = data.split(":", 3)
            if resolution not in {"CONFIRMED_PUBLISHED", "CONFIRMED_NOT_PUBLISHED", "CANCEL"}:
                raise ValueError("invalid reconciliation action")
            await _services(context)["content"].resolve_reconciliation(UUID(post_id), resolution, _admin_id(update))
            if resolution == "CONFIRMED_PUBLISHED":
                message = "Marked published after your channel check. The Telegram message ID could not be recovered."
            elif resolution == "CONFIRMED_NOT_PUBLISHED":
                message = "Cleared for rescheduling. Open the approved post and choose a new publication time."
            else:
                message = "Uncertain post cancelled."
            await _present(update, message, InlineKeyboardMarkup([[_button("Review reconciliation", "mkt:reconciliation:0")], _back()]))
        elif data.startswith("mkt:calendar:"):
            await _show_calendar(update, context, int(data.split(":", 2)[2]))
        elif data.startswith("mkt:calendar_slot:"):
            await _calendar_slot(update, context, UUID(data.split(":", 2)[2]))
        elif data.startswith("mkt:calendar_action:"):
            _, _, slot_id, action = data.split(":", 3)
            await _calendar_action(update, context, UUID(slot_id), action)
        elif data == "mkt:calendar_propose":
            await _propose_calendar(update, context)
        elif data == "mkt:calendar_add":
            context.user_data["pending_action"] = {"kind": "calendar_topic"}
            await _present(update, "Send the topic for the new calendar slot.", InlineKeyboardMarkup([_back()]), parse_mode=None)
        elif data.startswith("mkt:scheduled:"):
            await _show_posts(update, context, "SCHEDULED", int(data.split(":", 2)[2]))
        elif data.startswith("mkt:published:"):
            await _show_posts(update, context, "PUBLISHED", int(data.split(":", 2)[2]))
        elif data == "mkt:strategy":
            await _show_strategy(update, context)
        elif data == "mkt:strategy_edit":
            await _strategy_fields(update, context)
        elif data.startswith("mkt:strategy_field:"):
            field = data.split(":", 2)[2]
            context.user_data["pending_action"] = {"kind": "strategy_field", "field": field}
            prompt = "Enter a timezone such as Africa/Addis_Ababa." if field == "default_timezone" else "Send the new value. For lists, separate entries with semicolons. For content and safety rules, send a JSON object."
            await _present(update, prompt, InlineKeyboardMarkup([_back()]), parse_mode=None)
        elif data == "mkt:analytics":
            await _show_analytics(update, context)
        elif data.startswith("mkt:analytics:"):
            await _show_analytics(update, context, data.split(":", 2)[2])
        elif data == "mkt:status":
            await _show_status(update, context)
        elif data == "mkt:cronjob":
            await _configure_cron_job_org(update, context)
        elif data == "mkt:test_channel":
            await _test_channel(update, context)
        else:
            await _present(update, "This menu action expired or is invalid. Reopen /admin.", _main_keyboard())
    except (ValueError, KeyError) as exc:
        logger.info("Invalid or expired administrator callback", extra={"error_type": type(exc).__name__})
        await _present(update, "This menu action expired or is invalid. Reopen /admin.", _main_keyboard())
    except Exception as exc:
        logger.exception("Administrator callback failed", extra={"callback_prefix": data.split(":", 2)[0:2]})
        await _present(update, "That action could not be completed. Check System Status and try again.", InlineKeyboardMarkup([_back()]))


def register_handlers(application: Application) -> None:
    application.add_error_handler(_telegram_error_handler)
    application.add_handler(TypeHandler(Update, load_user_language), group=-2)
    application.add_handler(TypeHandler(Update, required_channel_gate), group=-1)
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("health", health_command))
    application.add_handler(CallbackQueryHandler(channel_admin_callback, pattern=r"^channel:"))
    application.add_handler(CallbackQueryHandler(user_dashboard_callback, pattern=r"^user:"))
    application.add_handler(CallbackQueryHandler(callback_handler, pattern=r"^mkt:"))
    from app.telegram.referral_handlers import register_referral_handlers
    from app.crm.telegram import register_crm_handlers
    from app.wallet.telegram import register_wallet_handlers
    from app.academic_projects.telegram import register_academic_project_handlers

    register_referral_handlers(application)
    register_crm_handlers(application)
    register_wallet_handlers(application)
    register_academic_project_handlers(application)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _collect_input))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, channel_admin_text), group=1)

