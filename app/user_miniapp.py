from __future__ import annotations

import logging
import re
import time
import asyncio
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx


logger = logging.getLogger(__name__)
USER_MINI_APP_HTML = Path(__file__).with_name("user_miniapp.html").read_text(encoding="utf-8")
_BOT_USERNAME = ""
_BOT_USERNAME_CHECKED_AT = 0.0
_PAGE_SIZE = 8


async def _bot_username(config: Any) -> str:
    """Resolve the bot's public name for referral links and Telegram handoffs."""
    global _BOT_USERNAME, _BOT_USERNAME_CHECKED_AT
    now = time.monotonic()
    if _BOT_USERNAME and now - _BOT_USERNAME_CHECKED_AT < 3600:
        return _BOT_USERNAME
    if now - _BOT_USERNAME_CHECKED_AT < 30:
        return _BOT_USERNAME
    token = config.telegram_bot_token.get_secret_value().strip()
    _BOT_USERNAME_CHECKED_AT = now
    if not token:
        return ""
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            response = await client.get(f"https://api.telegram.org/bot{token}/getMe")
            response.raise_for_status()
            payload = response.json()
        username = str((payload.get("result") or {}).get("username") or "").strip().lstrip("@")
        if re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            _BOT_USERNAME = username
    except Exception as exc:
        logger.info("Could not resolve the public Telegram bot username", extra={"error_type": type(exc).__name__})
    return _BOT_USERNAME


def _clean_int(value: object, default: int = 0) -> int:
    try:
        return max(0, min(int(value), 10_000))
    except (TypeError, ValueError):
        return default


def _project_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "project_code": str(row.get("project_code") or ""),
        "service_type": str(row.get("service_type") or ""),
        "project_title": str(row.get("project_title") or ""),
        "status": str(row.get("status") or ""),
        "progress_percent": max(0, min(int(row.get("progress_percent") or 0), 100)),
        "deadline": str(row.get("deadline") or ""),
        "updated_at": str(row.get("updated_at") or row.get("created_at") or ""),
    }


async def _user_role(services: dict[str, Any], telegram_user_id: int) -> str:
    config = services["config"]
    if telegram_user_id in config.admin_ids:
        return "admin"
    if await services["academic_projects"].is_active_staff(telegram_user_id):
        return "staff"
    return "customer"


def _safe_topup(row: dict[str, Any]) -> dict[str, Any]:
    """Keep provider diagnostics and staff review notes out of the customer UI."""
    return {
        "amount": str(row.get("amount") or 0),
        "status": str(row.get("status") or "PENDING"),
        "created_at": str(row.get("created_at") or ""),
        "decided_at": str(row.get("decided_at") or ""),
        "expected_etb": str(row.get("payment_expected_amount_etb") or row.get("payment_base_amount_etb") or ""),
        "discount_percent": str(row.get("coin_discount_percent") or "0"),
    }


async def _dashboard(services: dict[str, Any], telegram_user_id: int, role: str, page: int) -> dict[str, Any]:
    config = services["config"]
    if role == "admin":
        return {"role": role, "demo_mode": bool(config.demo_mode)}

    wallet = services["wallet"]
    projects = services["academic_projects"]
    referrals = services["referrals"]
    crm = services["crm"]
    page = _clean_int(page)
    referral_rows = await referrals.dashboard(telegram_user_id)
    payout_rows = await referrals.commission_withdrawal_dashboard(telegram_user_id)
    gathered = await asyncio.gather(
        wallet.requests_for_user(telegram_user_id, page, _PAGE_SIZE),
        wallet.ledger_for_user(telegram_user_id, page, _PAGE_SIZE),
        projects.list_for_user(telegram_user_id, page, _PAGE_SIZE),
        projects.list_for_staff(telegram_user_id, page, _PAGE_SIZE) if role == "staff" else asyncio.sleep(0, result=([], 0)),
        referrals.referral_history(telegram_user_id, page, _PAGE_SIZE),
        referrals.reward_history(telegram_user_id, page, _PAGE_SIZE),
        referrals.withdrawal_history_for_user(telegram_user_id, page, _PAGE_SIZE),
        crm.preferences(telegram_user_id),
        crm.language(telegram_user_id),
        wallet.balance(telegram_user_id),
        referrals.payout_profile(telegram_user_id),
        referrals.top_referrers(5),
        _bot_username(config),
    )
    (
        topups_raw,
        ledger_raw,
        (customer_rows, customer_total),
        (staff_rows, staff_total),
        referral_history_raw,
        reward_history_raw,
        (withdrawal_rows, withdrawal_total),
        preferences,
        language,
        wallet_balance,
        payout_profile,
        leaderboard,
        bot_username,
    ) = gathered
    topups_more = len(topups_raw) > _PAGE_SIZE
    ledger_more = len(ledger_raw) > _PAGE_SIZE
    topups = [_safe_topup(row) for row in topups_raw[:_PAGE_SIZE]]
    ledger = [
        {
            "amount": str(row.get("amount") or 0),
            "balance_after": str(row.get("balance_after") or 0),
            "entry_type": str(row.get("entry_type") or "ACTIVITY"),
            "note": str(row.get("note") or "")[:180],
            "created_at": str(row.get("created_at") or ""),
        }
        for row in ledger_raw[:_PAGE_SIZE]
    ]

    result: dict[str, Any] = {
        "role": role,
        "demo_mode": bool(config.demo_mode),
        "bot_username": bot_username,
        "wallet_balance": str(wallet_balance),
        "coin_rate_etb": str(config.system_coin_topup_rate) if config.system_coin_topup_rate is not None else None,
        "wallet_topups": {"items": topups, "page": page, "has_more": topups_more},
        "wallet_ledger": {"items": ledger, "page": page, "has_more": ledger_more},
        "projects": {
            "items": [_project_summary(row) for row in customer_rows],
            "page": page,
            "total": customer_total,
            "has_more": (page + 1) * _PAGE_SIZE < customer_total,
        },
        "staff_projects": {
            "items": [_project_summary(row) for row in staff_rows],
            "page": page,
            "total": staff_total,
            "has_more": (page + 1) * _PAGE_SIZE < staff_total,
        },
        "referral_balances": [
            {
                "participant_id": str(row.get("participant_id") or ""),
                "campaign_id": str(row.get("campaign_id") or ""),
                "referral_code": str(row.get("referral_code") or ""),
                "campaign_name": str(row.get("campaign_name") or "Referral rewards"),
                "currency": str(row.get("currency") or "ETB"),
                "total_referrals": int(row.get("total_referrals") or 0),
                "qualified_referrals": int(row.get("qualified_referrals") or 0),
                "pending_rewards": str(row.get("pending_rewards") or 0),
                "approved_rewards": str(row.get("approved_rewards") or 0),
                "available_balance": str(row.get("available_balance") or 0),
                "reserved_balance": str(row.get("reserved_balance") or 0),
                "total_paid": str(row.get("total_paid") or 0),
                "minimum_withdrawal_amount": str(row.get("minimum_withdrawal_amount") or 0),
            }
            for row in referral_rows
        ],
        "payout_balances": [
            {
                "participant_id": str(row.get("participant_id") or ""),
                "campaign_name": str(row.get("campaign_name") or "Referral rewards"),
                "currency": str(row.get("currency") or "ETB"),
                "available_balance": str(row.get("available_balance") or 0),
                "minimum_withdrawal_amount": str(row.get("minimum_withdrawal_amount") or 0),
            }
            for row in payout_rows
            if str(row.get("currency") or "ETB").upper() == "ETB"
        ],
        "referral_history": {
            "items": [
                {
                    "referred_name": str(row.get("referred_name") or "Telegram user"),
                    "referred_username": str(row.get("referred_username") or ""),
                    "qualification_status": str(row.get("qualification_status") or "PENDING"),
                    "attributed_at": str(row.get("attributed_at") or ""),
                    "qualified_at": str(row.get("qualified_at") or ""),
                }
                for row in referral_history_raw[:_PAGE_SIZE]
            ],
            "page": page,
            "has_more": len(referral_history_raw) == _PAGE_SIZE,
        },
        "reward_history": {
            "items": [
                {
                    "referred_name": str(row.get("referred_name") or "Telegram user"),
                    "referred_username": str(row.get("referred_username") or ""),
                    "transaction_type": str(row.get("transaction_type") or "REWARD"),
                    "amount": str(row.get("amount") or 0),
                    "currency": str(row.get("currency") or "ETB"),
                    "balance_bucket": str(row.get("balance_bucket") or ""),
                    "reason": str(row.get("reason") or "")[:180],
                    "created_at": str(row.get("created_at") or ""),
                }
                for row in reward_history_raw[:_PAGE_SIZE]
            ],
            "page": page,
            "has_more": len(reward_history_raw) == _PAGE_SIZE,
        },
        "leaderboard": leaderboard,
        "payout_profile": payout_profile,
        "withdrawal_history": {
            "items": [
                {
                    "id": str(row.get("id") or ""),
                    "amount": str(row.get("requested_amount") or 0),
                    "currency": str(row.get("currency") or "ETB"),
                    "status": str(row.get("status") or ""),
                    "account_masked": str(row.get("payout_details_masked") or ""),
                    "created_at": str(row.get("created_at") or ""),
                    "paid_at": str(row.get("paid_at") or ""),
                    "rejection_reason": str(row.get("rejection_reason") or "")[:200],
                }
                for row in withdrawal_rows
            ],
            "page": page,
            "total": withdrawal_total,
            "has_more": (page + 1) * _PAGE_SIZE < withdrawal_total,
        },
        "language": language,
        "preferences": {
            "transactional_messages_enabled": bool(preferences.get("transactional_messages_enabled", True)),
            "marketing_messages_enabled": bool(preferences.get("marketing_messages_enabled", False)),
            "feedback_requests_enabled": bool(preferences.get("feedback_requests_enabled", True)),
        },
        "project_page": page,
    }
    return result


async def _project_for_actor(services: dict[str, Any], telegram_user_id: int, role: str, project_id: str) -> dict[str, Any] | None:
    if role == "staff":
        return await services["academic_projects"].get_for_staff(project_id, telegram_user_id)
    return await services["academic_projects"].get_for_user(project_id, telegram_user_id)


def _staff_delivered_files(file_rows: list[dict[str, Any]], role: str) -> list[dict[str, Any]]:
    safe: list[dict[str, Any]] = []
    for row in file_rows:
        if role == "customer" and not row.get("sent_to_customer_at"):
            continue
        safe.append({
            "file_name": str(row.get("file_name") or "Project file")[:180],
            "category": str(row.get("category") or "FILE")[:80],
            "file_size_bytes": int(row.get("file_size_bytes") or 0),
            "created_at": str(row.get("created_at") or ""),
            "delivered_at": str(row.get("sent_to_customer_at") or ""),
        })
    return safe


async def dispatch_user_action(
    services: dict[str, Any], telegram_user_id: int, action: str, params: dict[str, object],
) -> object:
    """Allowlisted user/staff actions; identity comes only from signed Telegram initData."""
    role = await _user_role(services, telegram_user_id)
    if action == "dashboard.get":
        return await _dashboard(services, telegram_user_id, role, _clean_int(params.get("page")))
    if role == "admin":
        raise ValueError("Open the Admin Mini App for administrator actions.")

    if action == "settings.language":
        language = str(params.get("language") or "")
        if language not in {"en", "am"}:
            raise ValueError("Choose English or Amharic.")
        await services["crm"].set_language(telegram_user_id, language)
        from app.i18n import set_cached_language
        set_cached_language(telegram_user_id, language)
        return {"language": language}

    if action == "settings.preference":
        preference = str(params.get("preference") or "")
        enabled = params.get("enabled")
        allowed = {"transactional_messages_enabled", "marketing_messages_enabled", "feedback_requests_enabled"}
        if preference not in allowed or not isinstance(enabled, bool):
            raise ValueError("That notification setting is not available.")
        saved = await services["crm"].set_preference(telegram_user_id, preference, enabled)
        return {"saved": bool(saved), "preference": preference, "enabled": enabled}

    if action == "wallet.promo.validate":
        if services["config"].demo_mode:
            raise ValueError("Coin top-ups are unavailable in this demo.")
        code = str(params.get("code") or "").strip()
        promo = await services["wallet"].active_discount_code(code)
        if not promo:
            raise ValueError("That promo code is invalid or has ended.")
        return {
            "promo_code": str(promo.get("promo_code") or ""),
            "discount_percent": str(promo.get("discount_percent") or 0),
            "reason": str(promo.get("reason") or "")[:160],
        }

    if action == "payout.account.save":
        return await services["referrals"].save_cbe_payout_account(
            telegram_user_id, str(params.get("account_holder") or ""), str(params.get("account_number") or ""),
        )

    if action == "payout.password.set":
        return await services["referrals"].set_withdrawal_password(
            telegram_user_id,
            str(params.get("new_password") or ""),
            str(params.get("current_password") or "") or None,
        )

    if action == "payout.withdraw":
        try:
            participant_id = UUID(str(params.get("participant_id") or ""))
            amount = Decimal(str(params.get("amount") or ""))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Choose a valid commission balance and amount.") from exc
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -4:
            raise ValueError("Enter a positive ETB amount with up to four decimal places.")
        allowed_rows = await services["referrals"].commission_withdrawal_dashboard(telegram_user_id)
        participant = next((row for row in allowed_rows if str(row.get("participant_id")) == str(participant_id)), None)
        if not participant or str(participant.get("currency") or "ETB").upper() != "ETB":
            raise ValueError("That referral balance is not available for a CBE payout.")
        if amount < Decimal(str(participant.get("minimum_withdrawal_amount") or 0)):
            raise ValueError("The amount is below the minimum withdrawal for this balance.")
        if amount > Decimal(str(participant.get("available_balance") or 0)):
            raise ValueError("The amount is higher than your available commission.")
        try:
            idempotency_key = UUID(str(params.get("idempotency_key") or "")) if params.get("idempotency_key") else None
        except ValueError as exc:
            raise ValueError("Refresh the payout form and try again.") from exc
        row = await services["referrals"].request_cbe_withdrawal(
            participant_id,
            telegram_user_id,
            amount,
            str(participant.get("currency") or "ETB"),
            str(params.get("password") or ""),
            idempotency_key,
        )
        return {
            "id": str(row.get("id") or ""),
            "requested_amount": str(row.get("requested_amount") or amount),
            "currency": str(row.get("currency") or "ETB"),
            "status": str(row.get("status") or "RESERVED"),
            "payout_method": "CBE",
            "payout_details_masked": str(row.get("payout_details_masked") or ""),
            "created_at": str(row.get("created_at") or ""),
        }

    if action in {"project.detail", "project.delete_draft", "project.rate"}:
        try:
            project_id = str(UUID(str(params.get("id") or "")))
        except (ValueError, TypeError) as exc:
            raise ValueError("Project not found.") from exc
        project = await _project_for_actor(services, telegram_user_id, role, project_id)
        if not project:
            raise ValueError("Project not found.")
        if action == "project.delete_draft":
            if role != "customer" or str(project.get("status") or "").upper() != "DRAFT":
                raise ValueError("Only your editable draft projects can be deleted.")
            file_rows = await services["academic_projects"].files(project_id)
            deleted = await services["academic_projects"].delete_draft(project_id, telegram_user_id)
            if not deleted:
                raise ValueError("This project is no longer an editable draft.")
            token = services["config"].telegram_bot_token.get_secret_value().strip()
            if token:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    semaphore = asyncio.Semaphore(10)

                    async def remove_stored_message(file_row: dict[str, Any]) -> None:
                        chat_id = file_row.get("storage_channel_id")
                        message_id = file_row.get("storage_message_id")
                        if not chat_id or not message_id:
                            return
                        try:
                            async with semaphore:
                                await client.post(
                                    f"https://api.telegram.org/bot{token}/deleteMessage",
                                    json={"chat_id": int(chat_id), "message_id": int(message_id)},
                                )
                        except Exception as exc:
                            logger.info("Deleted project draft left an uncopied Telegram file message", extra={"error_type": type(exc).__name__})
                    await asyncio.gather(*(remove_stored_message(row) for row in file_rows))
            return {"deleted": True}

        if action == "project.rate":
            if role != "customer" or str(project.get("status") or "").upper() not in {"DELIVERED", "COMPLETED"}:
                raise ValueError("You can rate this project after delivery.")
            try:
                rating = int(params.get("rating"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Choose a rating from one to five stars.") from exc
            if rating not in range(1, 6):
                raise ValueError("Choose a rating from one to five stars.")
            current = await services["academic_projects"].customer_rating(project_id)
            if current:
                raise ValueError("Your rating for this project has already been recorded.")
            saved = await services["academic_projects"].submit_customer_rating(project_id, telegram_user_id, rating)
            if saved.get("outcome") != "RATING_SAVED":
                raise ValueError("The rating could not be saved. Reopen the project and try again.")
            staff_id = saved.get("staff_telegram_user_id")
            token = services["config"].telegram_bot_token.get_secret_value().strip()
            if staff_id and token:
                try:
                    async with httpx.AsyncClient(timeout=3.0) as client:
                        await client.post(
                            f"https://api.telegram.org/bot{token}/sendMessage",
                            json={
                                "chat_id": int(staff_id),
                                "text": f"⭐ Your work on {project.get('project_code') or 'a project'} received {rating}/5 from the customer. The rating has been recorded.",
                            },
                        )
                except Exception as exc:
                    logger.info("Could not notify project staff about a Mini App rating", extra={"error_type": type(exc).__name__})
            return {"rating": rating, "saved": True}

        events = await services["academic_projects"].events(project_id, 30)
        files = await services["academic_projects"].files(project_id)
        rating = await services["academic_projects"].customer_rating(project_id) if role == "customer" else None
        return {
            "project": _project_summary(project),
            "events": [
                {
                    "event_type": str(row.get("event_type") or ""),
                    "note": str((row.get("details") or {}).get("note") or "")[:700]
                    if row.get("event_type") in {"PROGRESS_UPDATED", "PROJECT_DELIVERED"} else "",
                    "created_at": str(row.get("created_at") or ""),
                }
                for row in events
                if row.get("event_type") in {"PROGRESS_UPDATED", "PROJECT_DELIVERED", "STATUS_CHANGED", "DELIVERY_ACCEPTED", "QUOTE_ACCEPTED"}
            ],
            "files": _staff_delivered_files(files, role),
            "rating": int(rating["rating"]) if rating and rating.get("rating") is not None else None,
            "can_rate": role == "customer" and str(project.get("status") or "").upper() in {"DELIVERED", "COMPLETED"} and not rating,
            "can_delete": role == "customer" and str(project.get("status") or "").upper() == "DRAFT",
        }

    raise ValueError("That Mini App action is not available for this account.")
