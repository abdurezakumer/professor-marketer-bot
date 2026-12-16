from __future__ import annotations

import secrets
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.config import Settings
from app.database.client import SupabaseDatabase, result_one, result_rows
from app.i18n import set_cached_language, translate
from app.referrals.models import ReferralCampaignDraft, VerifiedPaymentEvent
from app.referrals.payout_crypto import decrypt_payout_details, encrypt_payout_details, mask_payout_details
from app.referrals.withdrawal_security import (
    hash_withdrawal_password,
    normalize_cbe_account_number,
    validate_account_holder,
    verify_withdrawal_password as check_withdrawal_password,
)

logger = logging.getLogger(__name__)


class ReferralService:
    """Referral business operations. Financial state changes are database RPCs."""

    def __init__(self, db: SupabaseDatabase, config: Settings) -> None:
        self.db = db
        self.config = config
        self.notification_sender = None

    def _require_rewards_enabled(self) -> None:
        if self.config.demo_mode:
            raise ValueError("Referral earnings and payouts are disabled in this free personal demo.")

    async def _notify(self, telegram_user_id: int, message: str) -> None:
        if not self.notification_sender:
            return
        try:
            try:
                language_code = await self.db.rpc("crm_get_language", {"p_telegram_user_id": telegram_user_id})
                language_code = "am" if getattr(language_code, "data", None) == "am" else "en"
                set_cached_language(telegram_user_id, language_code)
            except Exception:
                pass
            await self.notification_sender(telegram_user_id, translate(message, telegram_user_id))
        except Exception:
            logger.exception("Referral event notification failed", extra={"telegram_user_id": telegram_user_id})

    async def create_campaign(self, draft: ReferralCampaignDraft, admin_id: int, idempotency_key: UUID) -> dict[str, Any]:
        self._require_rewards_enabled()
        if draft.reward_percentage is not None and draft.reward_percentage > Decimal(str(self.config.max_referral_reward_percentage)):
            raise ValueError(f"Reward percentage exceeds the configured {self.config.max_referral_reward_percentage:g}% system maximum.")
        payload = draft.model_dump(mode="json")
        payload["created_by"] = admin_id
        row = result_one(await self.db.rpc("create_referral_campaign", {
            "p_campaign": payload,
            "p_admin": admin_id,
            "p_idempotency_key": str(idempotency_key),
        }))
        if not row:
            raise RuntimeError("Database did not return the saved campaign.")
        return row

    async def campaign(self, campaign_id: UUID) -> dict[str, Any] | None:
        return result_one(await self.db.execute(
            self.db.client.table("referral_campaigns").select("*").eq("id", str(campaign_id)).limit(1)
        ))

    async def list_campaigns(self, status: str | None = None, page: int = 0, page_size: int = 6) -> list[dict[str, Any]]:
        query = self.db.client.table("referral_campaigns").select(
            "id,name,status,reward_type,reward_amount,reward_percentage,currency,campaign_start_at,campaign_end_at,budget_limit,budget_reserved,budget_spent"
        )
        if status:
            query = query.eq("status", status)
        query = query.order("created_at", desc=True).range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        return result_rows(await self.db.execute(query))

    async def set_campaign_status(self, campaign_id: UUID, status: str, admin_id: int) -> dict[str, Any]:
        self._require_rewards_enabled()
        if status not in {"ACTIVE", "PAUSED", "CANCELLED"}:
            raise ValueError("Unsupported campaign status change.")
        row = result_one(await self.db.rpc("set_referral_campaign_status", {
            "p_campaign_id": str(campaign_id), "p_status": status, "p_admin": admin_id,
        }))
        if not row:
            raise RuntimeError("The campaign status was not updated.")
        return row

    async def activate_campaign(self, campaign_id: UUID, admin_id: int) -> dict[str, Any]:
        return await self.set_campaign_status(campaign_id, "ACTIVE", admin_id)

    async def update_campaign_draft(self, campaign_id: UUID, draft: ReferralCampaignDraft, admin_id: int) -> dict[str, Any]:
        self._require_rewards_enabled()
        if draft.reward_percentage is not None and draft.reward_percentage > Decimal(str(self.config.max_referral_reward_percentage)):
            raise ValueError(f"Reward percentage exceeds the configured {self.config.max_referral_reward_percentage:g}% system maximum.")
        row = result_one(await self.db.rpc("update_referral_campaign_draft", {
            "p_campaign_id": str(campaign_id), "p_campaign": draft.model_dump(mode="json"), "p_admin": admin_id,
        }))
        if not row:
            raise RuntimeError("The campaign draft was not updated.")
        return row

    async def campaign_report(self, campaign_id: UUID) -> dict[str, Any]:
        return result_one(await self.db.rpc("referral_campaign_report", {"p_campaign_id": str(campaign_id)})) or {}

    async def compare_campaigns(self, page: int = 0) -> list[dict[str, Any]]:
        campaigns = await self.list_campaigns(status=None, page=page, page_size=6)
        reports = []
        for campaign in campaigns:
            report = await self.campaign_report(UUID(campaign["id"]))
            if report:
                reports.append(report)
        return reports

    async def campaign_lifecycle(self) -> list[dict[str, Any]]:
        return result_rows(await self.db.rpc("process_referral_campaign_lifecycle", {}))

    async def can_promote(self, campaign_id: UUID) -> bool:
        result = await self.db.rpc("check_referral_promotion", {"p_campaign_id": str(campaign_id), "p_post_id": None})
        return bool(getattr(result, "data", False))

    @staticmethod
    def campaign_content_context(campaign: dict[str, Any]) -> dict[str, Any]:
        return {
            "campaign_id": str(campaign["id"]),
            "campaign_name": campaign["name"],
            "description": campaign["description"],
            "reward_type": campaign["reward_type"],
            "reward_amount": str(campaign["reward_amount"]) if campaign.get("reward_amount") is not None else None,
            "reward_percentage": str(campaign["reward_percentage"]) if campaign.get("reward_percentage") is not None else None,
            "currency": campaign["currency"],
            "campaign_start_at": campaign["campaign_start_at"],
            "campaign_end_at": campaign["campaign_end_at"],
            "minimum_qualifying_amount": str(campaign["minimum_qualifying_amount"]),
            "maximum_reward_per_order": str(campaign["maximum_reward_per_order"]) if campaign.get("maximum_reward_per_order") is not None else None,
            "maximum_reward_per_customer": str(campaign["maximum_reward_per_customer"]) if campaign.get("maximum_reward_per_customer") is not None else None,
            "maximum_reward_per_referrer": str(campaign["maximum_reward_per_referrer"]) if campaign.get("maximum_reward_per_referrer") is not None else None,
            "minimum_withdrawal_amount": str(campaign["minimum_withdrawal_amount"]),
            "eligible_services": campaign.get("eligible_services") or [],
            "target_audience": campaign.get("target_audience"),
            "terms": campaign["terms"],
            "editorial_guardrails": [
                "Use only the exact reward, currency, dates, eligibility, minimum purchase, and withdrawal terms provided.",
                "Do not mention the campaign budget or promise income or guaranteed outcomes.",
                "If a term cannot be stated accurately, omit it and direct readers to view the full rules in the bot.",
            ],
        }

    async def active_campaigns(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        result = await self.db.execute(
            self.db.client.table("referral_campaigns").select(
                "id,name,description,objective,reward_type,reward_amount,reward_percentage,currency,currency_minor_units,"
                "minimum_qualifying_amount,maximum_reward_per_order,minimum_withdrawal_amount,eligible_services,"
                "target_audience,landing_message,campaign_start_at,campaign_end_at,attribution_window_days,new_customer_only,terms,system_campaign_key"
            ).eq("status", "ACTIVE").lte("campaign_start_at", now).gt("campaign_end_at", now)
            .order("campaign_end_at")
        )
        return result_rows(result)

    async def ensure_service_commission_campaign(self) -> dict[str, Any]:
        if self.config.demo_mode:
            return {}
        percentage = Decimal(str(self.config.referral_service_commission_percentage))
        if percentage > Decimal(str(self.config.max_referral_reward_percentage)):
            raise ValueError("REFERRAL_SERVICE_COMMISSION_PERCENTAGE exceeds MAX_REFERRAL_REWARD_PERCENTAGE.")
        campaign = result_one(await self.db.rpc("ensure_referral_service_commission_campaign", {
            "p_reward_percentage": str(percentage),
            "p_currency": "ETB",
            "p_minimum_withdrawal_amount": str(self.config.referral_service_commission_minimum_withdrawal),
        })) or {}
        if campaign.get("id"):
            customer_terms = {
                "description": "Earn Birr commission from each referred customer’s verified coin top-ups and eligible service payments for one year after their referral.",
                "objective": "Reward referral marketers when referred customers complete verified coin top-ups or service payments.",
                "landing_message": "Share your unique referral link. Verified coin top-ups and eligible service payments by your referred customer can earn you Birr commission for one year.",
                "terms": "The first valid referral link used for a Telegram account is retained. Earn the campaign percentage of verified, non-refunded coin top-ups and eligible service payments in ETB during the 365 days after attribution. Top-up commission is based on the confirmed amount paid. Only approved or trusted-verified payments qualify. Rewards may be reviewed for suspicious activity and are reversed for refunds. Birr withdrawals are limited to earned commission and are subject to the stated minimum. Referral links must be shared lawfully and without spam, misleading claims, self-referrals, or fake accounts. Earnings are not guaranteed.",
            }
            await self.db.execute(
                self.db.client.table("referral_campaigns").update(customer_terms).eq("id", campaign["id"])
            )
            campaign.update(customer_terms)
        return campaign

    async def accept_campaign_terms(self, telegram_user_id: int, campaign_id: UUID) -> dict[str, Any]:
        self._require_rewards_enabled()
        code = secrets.token_hex(8).upper()
        row = result_one(await self.db.rpc("register_referral_participant", {
            "p_telegram_user_id": telegram_user_id,
            "p_campaign_id": str(campaign_id),
            "p_referral_code": code,
        }))
        if not row:
            raise RuntimeError("Could not enroll this Telegram account in the referral program.")
        return row

    async def attribute_start(self, code: str, referred_telegram_user_id: int) -> dict[str, Any] | None:
        if self.config.demo_mode:
            return None
        if not code or not (6 <= len(code) <= 32) or not code.isalnum():
            return None
        return result_one(await self.db.rpc("record_referral_start", {
            "p_referral_code": code.upper(),
            "p_referred_telegram_user_id": referred_telegram_user_id,
        }))

    async def participant_for_user(self, telegram_user_id: int, campaign_id: UUID | None = None) -> dict[str, Any] | None:
        query = self.db.client.table("referral_participants").select("*").eq("telegram_user_id", telegram_user_id)
        if campaign_id:
            query = query.eq("campaign_id", str(campaign_id))
        row = result_one(await self.db.execute(query.order("created_at", desc=True).limit(1)))
        return row

    async def participant_by_id(self, participant_id: UUID) -> dict[str, Any] | None:
        return result_one(await self.db.execute(
            self.db.client.table("referral_participants").select("id,telegram_user_id,campaign_id,status")
            .eq("id", str(participant_id)).limit(1)
        ))

    async def dashboard(self, telegram_user_id: int) -> list[dict[str, Any]]:
        await self.ensure_service_commission_participant(telegram_user_id)
        return result_rows(await self.db.rpc("referral_participant_dashboard", {"p_telegram_user_id": telegram_user_id}))

    async def commission_withdrawal_dashboard(self, telegram_user_id: int) -> list[dict[str, Any]]:
        await self.ensure_service_commission_participant(telegram_user_id)
        return result_rows(await self.db.rpc("referral_commission_withdrawal_dashboard", {
            "p_telegram_user_id": telegram_user_id,
        }))

    async def _payout_profile_record(self, telegram_user_id: int) -> dict[str, Any] | None:
        return result_one(await self.db.execute(
            self.db.client.table("referral_payout_profiles")
            .select("telegram_user_id,payout_method,account_details_ciphertext,account_details_masked,withdrawal_password_salt,withdrawal_password_hash,password_locked_until")
            .eq("telegram_user_id", telegram_user_id).limit(1)
        ))

    async def payout_profile(self, telegram_user_id: int) -> dict[str, Any] | None:
        """Return only the fields the account owner may safely display."""
        row = await self._payout_profile_record(telegram_user_id)
        if not row:
            return None
        return {
            "payout_method": "CBE",
            "account_details_masked": str(row.get("account_details_masked") or ""),
            "has_password": bool(row.get("withdrawal_password_hash")),
        }

    async def withdrawal_history_for_user(
        self, telegram_user_id: int, page: int = 0, page_size: int = 10,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return safe withdrawal status fields for this user's own referral participants."""
        participants = result_rows(await self.db.execute(
            self.db.client.table("referral_participants").select("id")
            .eq("telegram_user_id", telegram_user_id).limit(1000)
        ))
        participant_ids = [str(row["id"]) for row in participants if row.get("id")]
        if not participant_ids:
            return [], 0
        bounded_page = max(0, min(int(page), 10_000))
        bounded_size = max(1, min(int(page_size), 50))
        result = await self.db.execute(
            self.db.client.table("withdrawal_requests")
            .select("id,requested_amount,currency,status,payout_method,payout_details_masked,created_at,updated_at,paid_at,rejection_reason", count="exact")
            .in_("participant_id", participant_ids)
            .order("created_at", desc=True)
            .range(bounded_page * bounded_size, bounded_page * bounded_size + bounded_size - 1)
        )
        return result_rows(result), int(getattr(result, "count", 0) or 0)

    async def save_cbe_payout_account(
        self, telegram_user_id: int, account_holder: str, account_number: str,
    ) -> dict[str, Any]:
        holder = validate_account_holder(account_holder)
        account = normalize_cbe_account_number(account_number)
        try:
            encrypted = encrypt_payout_details(
                f"{holder} | {account}",
                self.config.referral_payout_encryption_key.get_secret_value() or None,
            )
        except ValueError as exc:
            if "REFERRAL_PAYOUT_ENCRYPTION_KEY" in str(exc):
                logger.error("CBE payout encryption is not configured")
                raise ValueError("Payout setup is temporarily unavailable. Please contact support.") from exc
            raise
        masked = mask_payout_details(account)
        row = result_one(await self.db.rpc("save_referral_cbe_payout_account", {
            "p_telegram_user_id": telegram_user_id,
            "p_account_details_ciphertext": encrypted,
            "p_account_details_masked": masked,
        }))
        if not row:
            raise RuntimeError("The CBE payout account could not be saved.")
        return {
            "payout_method": "CBE",
            "account_details_masked": str(row.get("account_details_masked") or masked),
            "has_password": bool(row.get("has_password")),
        }

    async def _verify_payout_password(
        self, telegram_user_id: int, profile: dict[str, Any], password: str,
    ) -> None:
        valid = check_withdrawal_password(
            password,
            str(profile.get("withdrawal_password_salt") or ""),
            str(profile.get("withdrawal_password_hash") or ""),
        )
        result = result_one(await self.db.rpc("record_referral_withdrawal_password_attempt", {
            "p_telegram_user_id": telegram_user_id,
            "p_password_valid": valid,
        })) or {}
        outcome = str(result.get("outcome") or "")
        if outcome == "LOCKED":
            raise ValueError("Too many incorrect password attempts. Try again in 30 minutes.")
        if not valid or outcome != "OK":
            raise ValueError("Withdrawal password is incorrect.")

    async def set_withdrawal_password(
        self, telegram_user_id: int, new_password: str, current_password: str | None = None,
    ) -> dict[str, Any]:
        profile = await self._payout_profile_record(telegram_user_id)
        if not profile:
            raise ValueError("Register your CBE account before setting a withdrawal password.")
        current_hash = str(profile.get("withdrawal_password_hash") or "")
        if current_hash:
            if not current_password:
                raise ValueError("Enter your current withdrawal password to change it.")
            await self._verify_payout_password(telegram_user_id, profile, current_password)
        elif current_password:
            raise ValueError("No withdrawal password is set yet. Enter a new password only.")

        salt, password_hash = hash_withdrawal_password(new_password)
        saved = await self.db.rpc("set_referral_withdrawal_password", {
            "p_telegram_user_id": telegram_user_id,
            "p_salt": salt,
            "p_password_hash": password_hash,
        })
        if getattr(saved, "data", None) is not True:
            value = getattr(saved, "data", None)
            if not (isinstance(value, list) and value and value[0] is True):
                raise RuntimeError("The withdrawal password was not saved.")
        return {"has_password": True}

    async def request_cbe_withdrawal(
        self, participant_id: UUID, telegram_user_id: int, amount: Decimal, currency: str,
        password: str, idempotency_key: UUID | None = None,
    ) -> dict[str, Any]:
        profile = await self._payout_profile_record(telegram_user_id)
        if not profile or profile.get("payout_method") != "CBE":
            raise ValueError("Register a CBE account before requesting a withdrawal.")
        if not profile.get("withdrawal_password_hash"):
            raise ValueError("Set a withdrawal password before requesting a withdrawal.")
        await self._verify_payout_password(telegram_user_id, profile, password)
        row = result_one(await self.db.rpc("request_cbe_referral_withdrawal", {
            "p_participant_id": str(participant_id),
            "p_telegram_user_id": telegram_user_id,
            "p_amount": str(amount),
            "p_currency": currency,
            "p_idempotency_key": str(idempotency_key or uuid4()),
        }))
        if not row:
            raise RuntimeError("The withdrawal request was not saved.")
        return row

    async def ensure_service_commission_participant(self, telegram_user_id: int) -> dict[str, Any] | None:
        """Provision an automatic commission link when referral rewards are enabled."""
        if self.config.demo_mode:
            return None
        campaigns = await self.active_campaigns()
        campaign = next((row for row in campaigns if row.get("system_campaign_key") == "service_commission_1y"), None)
        if not campaign:
            return None
        campaign_id = UUID(str(campaign["id"]))
        participant = await self.participant_for_user(telegram_user_id, campaign_id)
        if participant:
            return participant
        try:
            return await self.accept_campaign_terms(telegram_user_id, campaign_id)
        except Exception:
            # A simultaneous dashboard open may have created the unique participant first.
            participant = await self.participant_for_user(telegram_user_id, campaign_id)
            if participant:
                return participant
            raise

    async def referral_history(self, telegram_user_id: int, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        participants = result_rows(await self.db.execute(
            self.db.client.table("referral_participants").select("id").eq("telegram_user_id", telegram_user_id)
        ))
        ids = [row["id"] for row in participants]
        if not ids:
            return []
        rows = result_rows(await self.db.execute(
            self.db.client.table("referral_attributions").select(
                "id,campaign_id,referred_telegram_user_id,attributed_at,qualification_status,qualified_at,risk_status"
            ).in_("participant_id", ids).order("attributed_at", desc=True)
            .range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))
        return await self._attach_referred_names(rows)

    async def reward_history(self, telegram_user_id: int, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        participants = result_rows(await self.db.execute(
            self.db.client.table("referral_participants").select("id").eq("telegram_user_id", telegram_user_id)
        ))
        ids = [row["id"] for row in participants]
        if not ids:
            return []
        rows = result_rows(await self.db.execute(
            self.db.client.table("reward_ledger").select(
                "reward_id,transaction_type,amount,currency,balance_bucket,reason,created_at"
            )
            .in_("participant_id", ids).order("created_at", desc=True)
            .range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))
        reward_ids = [str(row["reward_id"]) for row in rows if row.get("reward_id")]
        if not reward_ids:
            return rows
        reward_rows = result_rows(await self.db.execute(
            self.db.client.table("referral_rewards")
            .select("id,referred_telegram_user_id")
            .in_("id", reward_ids)
        ))
        by_reward = {str(row["id"]): row for row in reward_rows}
        for row in rows:
            reward = by_reward.get(str(row.get("reward_id") or ""))
            if reward:
                row["referred_telegram_user_id"] = reward.get("referred_telegram_user_id")
        return await self._attach_referred_names(rows)

    async def _attach_referred_names(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        user_ids = sorted({
            int(row["referred_telegram_user_id"])
            for row in rows
            if row.get("referred_telegram_user_id") is not None
        })
        if not user_ids:
            return rows
        customers = result_rows(await self.db.execute(
            self.db.client.table("crm_customers")
            .select("telegram_user_id,telegram_username,display_name")
            .in_("telegram_user_id", user_ids)
        ))
        by_user = {int(row["telegram_user_id"]): row for row in customers}
        for row in rows:
            referred_id = row.get("referred_telegram_user_id")
            if referred_id is None:
                continue
            customer = by_user.get(int(referred_id), {})
            name = str(customer.get("display_name") or "").strip()
            username = str(customer.get("telegram_username") or "").strip().lstrip("@")
            if not name or name == "Telegram customer":
                name = f"@{username}" if username else "Telegram user"
            row["referred_name"] = name
            row["referred_username"] = f"@{username}" if username else None
        return rows

    async def top_referrers(self, limit: int = 5) -> list[dict[str, Any]]:
        response = await self.db.rpc("referral_top_referrers", {
            "p_limit": max(1, min(int(limit), 5)),
        })
        return result_rows(response)

    async def request_withdrawal(
        self, participant_id: UUID, telegram_user_id: int, amount: Decimal, currency: str, payout_method: str, payout_details: str,
        idempotency_key: UUID | None = None,
    ) -> dict[str, Any]:
        raise ValueError("Register a CBE account and use the password-protected withdrawal flow.")

    async def request_withdrawal_encrypted(
        self, participant_id: UUID, telegram_user_id: int, amount: Decimal, currency: str, payout_method: str,
        ciphertext: str, masked: str, idempotency_key: UUID,
    ) -> dict[str, Any]:
        raise ValueError("Only the saved CBE account can be used for referral withdrawals.")

    async def withdrawals(self, status: str | None = None, page: int = 0, page_size: int = 6) -> list[dict[str, Any]]:
        query = self.db.client.table("withdrawal_requests").select(
            "id,participant_id,requested_amount,currency,status,payout_method,payout_details_masked,available_balance_at_request,created_at"
        )
        if status:
            query = query.eq("status", status)
        rows = result_rows(await self.db.execute(
            query.order("created_at", desc=True).range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))
        participant_ids = list({row["participant_id"] for row in rows})
        if participant_ids:
            people = result_rows(await self.db.execute(
                self.db.client.table("referral_participants").select("id,telegram_user_id")
                .in_("id", participant_ids)
            ))
            user_by_participant = {person["id"]: person["telegram_user_id"] for person in people}
            for row in rows:
                row["telegram_user_id"] = user_by_participant.get(row["participant_id"])
        return rows

    async def withdrawal(self, withdrawal_id: UUID) -> dict[str, Any] | None:
        row = result_one(await self.db.execute(
            self.db.client.table("withdrawal_requests").select("*").eq("id", str(withdrawal_id)).limit(1)
        ))
        if row:
            participant = await self.participant_by_id(UUID(row["participant_id"]))
            row["telegram_user_id"] = participant.get("telegram_user_id") if participant else None
        return row

    async def private_payout_details(self, withdrawal_id: UUID, admin_telegram_user_id: int) -> str:
        row = await self.withdrawal(withdrawal_id)
        if not row:
            raise ValueError("Withdrawal request not found.")
        details = decrypt_payout_details(
            row["payout_details_ciphertext"],
            self.config.referral_payout_encryption_key.get_secret_value() or None,
        )
        await self.db.execute(self.db.client.table("admin_audit_logs").insert({
            "admin_telegram_id": admin_telegram_user_id,
            "action": "referral_payout_details_viewed",
            "entity_type": "withdrawal_request",
            "entity_id": str(withdrawal_id),
            "metadata": {"access_surface": "telegram_private_chat"},
        }))
        return details

    async def decide_withdrawal(
        self, withdrawal_id: UUID, decision: str, admin_id: int, *, reason: str | None = None, payment_reference: str | None = None,
    ) -> dict[str, Any]:
        if decision not in {"APPROVE", "REJECT", "PAID"}:
            raise ValueError("Unsupported withdrawal action.")
        row = result_one(await self.db.rpc("decide_referral_withdrawal", {
            "p_withdrawal_id": str(withdrawal_id), "p_decision": decision, "p_admin": admin_id,
            "p_reason": (reason or "")[:500], "p_payment_reference": (payment_reference or "")[:160],
        }))
        if not row:
            raise RuntimeError("Withdrawal status was not updated.")
        return row

    async def list_rewards(self, status: str | None = None, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        query = self.db.client.table("referral_rewards").select(
            "id,campaign_id,participant_id,qualifying_order_id,qualifying_payment_id,reward_amount,currency,status,risk_status,created_at"
        )
        if status:
            query = query.eq("status", status)
        return result_rows(await self.db.execute(
            query.order("created_at", desc=True).range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))

    async def participants(self, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        return result_rows(await self.db.execute(
            self.db.client.table("referral_participants").select("id,campaign_id,telegram_user_id,referral_code,status,terms_accepted_at")
            .order("created_at", desc=True).range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))

    async def ledger_events(self, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        return result_rows(await self.db.execute(
            self.db.client.table("reward_ledger").select("id,participant_id,reward_id,withdrawal_id,transaction_type,balance_bucket,amount,currency,reason,created_at")
            .order("created_at", desc=True).range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))

    async def approve_reward(self, reward_id: UUID, admin_id: int) -> dict[str, Any]:
        self._require_rewards_enabled()
        row = result_one(await self.db.rpc("approve_referral_reward", {
            "p_reward_id": str(reward_id), "p_admin": admin_id,
        }))
        if not row:
            raise RuntimeError("Reward could not be approved.")
        return row

    async def risk_events(self, page: int = 0, page_size: int = 8) -> list[dict[str, Any]]:
        return result_rows(await self.db.execute(
            self.db.client.table("referral_risk_events").select("id,campaign_id,participant_id,referred_telegram_user_id,risk_type,severity,details,status,created_at")
            .eq("status", "OPEN").order("created_at", desc=True)
            .range(max(0, page) * page_size, max(0, page) * page_size + page_size - 1)
        ))

    async def resolve_risk(self, event_id: UUID, outcome: str, admin_id: int, reason: str) -> dict[str, Any]:
        self._require_rewards_enabled()
        if outcome not in {"CLEAR", "CONFIRM_VIOLATION"} or not reason.strip():
            raise ValueError("Choose a valid risk outcome and provide a reason.")
        row = result_one(await self.db.rpc("resolve_referral_risk_event", {
            "p_event_id": str(event_id), "p_outcome": outcome, "p_admin": admin_id, "p_reason": reason[:500],
        }))
        if not row:
            raise RuntimeError("Risk review could not be saved.")
        return row

    async def participant_count(self) -> int:
        result = await self.db.execute(self.db.client.table("referral_participants").select("id", count="exact").limit(1))
        return int(getattr(result, "count", 0) or 0)

    async def analytics(self, period: str = "week") -> dict[str, Any]:
        end = datetime.now(timezone.utc)
        days = {"day": 1, "week": 7, "month": 30}.get(period)
        if not days:
            raise ValueError("Choose day, week, or month.")
        return result_one(await self.db.rpc("referral_analytics_report", {
            "p_from": (end - timedelta(days=days)).isoformat(), "p_to": end.isoformat(),
        })) or {}

    async def on_qualifying_payment_verified(self, event: VerifiedPaymentEvent) -> dict[str, Any]:
        """Call only from a trusted order/payment backend after server-side verification."""
        self._require_rewards_enabled()
        if event.payment_status != "VERIFIED" or event.refund_status != "NOT_REFUNDED":
            raise ValueError("Only verified, non-refunded payment events can enter referral processing.")
        row = result_one(await self.db.rpc("process_verified_referral_payment", {
            "p_payment": event.model_dump(mode="json"),
            "p_max_reward_percentage": str(self.config.max_referral_reward_percentage),
            "p_risk_review_enabled": self.config.referral_risk_review_enabled,
        }))
        result = row or {"outcome": "NO_REWARD"}
        await self._notify_payment_reward(result)
        return result

    async def notify_coin_topup_commission(self, request_id: UUID | str) -> None:
        payment_id = f"system-coin-topup:{request_id}"
        reward = result_one(await self.db.execute(
            self.db.client.table("referral_rewards")
            .select("id,participant_id,reward_amount,currency,status")
            .eq("qualifying_payment_id", payment_id).limit(1)
        ))
        if not reward:
            return
        participant = await self.participant_by_id(UUID(str(reward["participant_id"])))
        if not participant:
            return
        status = str(reward.get("status") or "")
        outcome = {
            "AVAILABLE": "AVAILABLE",
            "APPROVED": "AVAILABLE",
            "PENDING_APPROVAL": "PENDING_APPROVAL",
            "PENDING_VALIDATION": "PENDING_VALIDATION",
        }.get(status)
        if not outcome:
            return
        await self._notify_payment_reward({
            "outcome": outcome,
            "reward_id": reward.get("id"),
            "participant_id": reward.get("participant_id"),
            "referrer_telegram_user_id": participant.get("telegram_user_id"),
            "reward_amount": reward.get("reward_amount"),
            "currency": reward.get("currency"),
        })

    async def process_coin_topup_commission_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Process queued referral rewards without coupling them to wallet credit."""
        return result_rows(await self.db.rpc("process_system_coin_topup_referral_commission_jobs", {
            "p_limit": max(1, min(int(limit), 100)),
        }))

    async def process_project_coin_commission_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        return result_rows(await self.db.rpc("process_academic_project_coin_commission_jobs", {
            "p_limit": max(1, min(int(limit), 100)),
        }))

    async def notify_project_coin_payment_reward(self, commission_result: dict[str, Any] | None) -> None:
        await self._notify_payment_reward(commission_result or {})

    async def review_academic_project_payment_receipt(
        self, project_id: UUID, admin_id: int, decision: str, note: str | None = None,
    ) -> dict[str, Any]:
        """Review the customer's receipt image and, on approval, confirm payment atomically."""
        self._require_rewards_enabled()
        row = result_one(await self.db.rpc("review_academic_project_payment_receipt", {
            "p_project": str(project_id),
            "p_admin": admin_id,
            "p_decision": decision,
            "p_review_note": note,
            "p_max_reward_percentage": str(self.config.max_referral_reward_percentage),
            "p_risk_review_enabled": self.config.referral_risk_review_enabled,
        }))
        if not row or not isinstance(row.get("project"), dict):
            raise RuntimeError("The database did not return the project receipt decision.")
        await self._notify_payment_reward(row.get("commission") or {})
        return row

    async def notify_project_payment_reward(self, commission_result: dict[str, Any] | None) -> None:
        """Notify a referrer after a project payment has been committed by SQL."""
        await self._notify_payment_reward(commission_result or {})

    async def _notify_payment_reward(self, result: dict[str, Any]) -> None:
        outcome = result.get("outcome")
        referrer_id = result.get("referrer_telegram_user_id")
        reward_text = f"{result.get('reward_amount')} {result.get('currency')}"
        if referrer_id and outcome == "AVAILABLE":
            await self._notify(referrer_id, f"A referred customer completed a verified payment. You earned {reward_text} in Birr commission; it is available in your referral dashboard.")
        elif referrer_id and outcome == "PENDING_APPROVAL":
            await self._notify(referrer_id, f"A referred customer completed a payment. Your {reward_text} Birr commission is awaiting administrator approval.")
            for admin_id in self.config.admin_ids:
                await self._notify(admin_id, f"Referral reward {reward_text} is awaiting administrator approval. Reward ID: {result.get('reward_id')}.")
        elif referrer_id and outcome == "PENDING_VALIDATION":
            await self._notify(referrer_id, "A referred customer payment was recorded. Your Birr commission is held for an additional review.")
            for admin_id in self.config.admin_ids:
                await self._notify(admin_id, f"Referral reward requires risk review. Reward ID: {result.get('reward_id')}.")

    async def on_payment_refunded(self, payment_id: str, refund_id: str, amount: Decimal, admin_or_service_actor: int) -> dict[str, Any]:
        self._require_rewards_enabled()
        if amount <= 0:
            raise ValueError("Refund amount must be positive.")
        return result_one(await self.db.rpc("reverse_referral_payment_reward", {
            "p_payment_id": payment_id[:160], "p_refund_id": refund_id[:160],
            "p_refund_amount": str(amount), "p_actor": admin_or_service_actor,
        })) or {"outcome": "NO_REWARD"}

