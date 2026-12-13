from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any
from uuid import UUID

from app.config import Settings
from app.database.client import SupabaseDatabase, result_one, result_rows

class SystemCoinWalletService:
    """System coin balances and manually reviewed image-receipt top-ups."""

    def __init__(self, db: SupabaseDatabase, config: Settings) -> None:
        self.db = db
        self.config = config

    def _require_enabled(self) -> None:
        if self.config.demo_mode:
            raise ValueError("System coin top-ups are disabled in this free personal demo.")

    async def balance(self, telegram_user_id: int) -> Decimal:
        row = result_one(await self.db.execute(
            self.db.client.table("system_coin_wallets").select("balance")
            .eq("telegram_user_id", telegram_user_id).limit(1)
        ))
        return Decimal(str((row or {}).get("balance") or 0))

    async def requests_for_user(self, telegram_user_id: int, page: int = 0, page_size: int = 5) -> list[dict[str, Any]]:
        page = max(0, min(int(page), 10_000))
        page_size = max(1, min(int(page_size), 20))
        first = page * page_size
        return result_rows(await self.db.execute(
            self.db.client.table("system_coin_topup_requests")
            .select("id,amount,status,review_note,created_at,decided_at,payment_provider,payment_verification_status,payment_amount_etb,payment_transaction_at,payment_payer_name,payment_expected_amount_etb,payment_base_amount_etb,coin_discount_percent,coin_discount_code")
            .eq("telegram_user_id", telegram_user_id)
            .order("created_at", desc=True).range(first, first + page_size)
        ))

    async def ledger_for_user(self, telegram_user_id: int, page: int = 0, page_size: int = 5) -> list[dict[str, Any]]:
        page = max(0, min(int(page), 10_000))
        page_size = max(1, min(int(page_size), 20))
        first = page * page_size
        return result_rows(await self.db.execute(
            self.db.client.table("system_coin_ledger")
            .select("amount,balance_after,entry_type,note,created_at")
            .eq("telegram_user_id", telegram_user_id)
            .order("created_at", desc=True).range(first, first + page_size)
        ))

    async def create_topup_request(
        self,
        telegram_user_id: int,
        coin_amount: Decimal,
        provider: str,
        transaction_id: str,
        payment_details: str,
        receipt_file_id: str | None,
        receipt_fingerprint: str | None,
        idempotency_key: UUID,
        storage_channel_id: int,
        storage_message_id: int,
        promo_code: str | None = None,
    ) -> dict[str, Any]:
        self._require_enabled()
        if not receipt_file_id or not receipt_fingerprint or not re.fullmatch(r"[a-f0-9]{64}", receipt_fingerprint):
            raise ValueError("Upload a receipt image before submitting a top-up.")
        rate = self.config.system_coin_topup_rate
        if rate is None:
            raise ValueError("The system coin ETB price is not configured.")
        expected_amount = (coin_amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result = await self.db.rpc("submit_system_coin_topup_receipt", {
            "p_telegram_user_id": telegram_user_id,
            "p_amount": str(coin_amount),
            "p_provider": provider,
            "p_transaction_id": transaction_id,
            "p_payment_details": payment_details[:500],
            "p_receipt_file_id": receipt_file_id,
            "p_receipt_fingerprint": receipt_fingerprint,
            "p_idempotency_key": str(idempotency_key),
            "p_base_expected_amount_etb": str(expected_amount),
            "p_storage_channel_id": storage_channel_id,
            "p_storage_message_id": storage_message_id,
            "p_promo_code": (promo_code or "").strip().upper() or None,
        })
        data = getattr(result, "data", None)
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, str):
            data = {"id": data}
        if not isinstance(data, dict):
            raise RuntimeError("The database did not return a top-up request result.")
        data.setdefault("amount", str(coin_amount))
        data.setdefault("payment_base_amount_etb", str(expected_amount))
        data.setdefault("payment_expected_amount_etb", str(expected_amount))
        return data

    async def active_discount_code(self, promo_code: str) -> dict[str, Any] | None:
        normalized = promo_code.strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{5,30}", normalized):
            return None
        return result_one(await self.db.execute(
            self.db.client.table("coin_discount_sessions")
            .select("id,promo_code,discount_percent,reason,status")
            .eq("promo_code", normalized).eq("status", "ACTIVE").limit(1)
        ))

    async def list_discount_sessions(self, page: int = 0, page_size: int = 20) -> list[dict[str, Any]]:
        page = max(0, min(int(page), 10_000))
        page_size = max(1, min(int(page_size), 50))
        first = page * page_size
        return result_rows(await self.db.execute(
            self.db.client.table("coin_discount_sessions")
            .select("id,promo_code,discount_percent,reason,status,content_post_id,created_by,created_at,activated_at,ended_at")
            .order("created_at", desc=True).range(first, first + page_size - 1)
        ))

    async def begin_discount_session(
        self, promo_code: str, discount_percent: Decimal, reason: str, admin_telegram_user_id: int,
    ) -> dict[str, Any]:
        try:
            result = result_one(await self.db.rpc("begin_coin_discount_session", {
                "p_promo_code": promo_code,
                "p_discount_percent": str(discount_percent),
                "p_reason": reason,
                "p_admin_telegram_user_id": admin_telegram_user_id,
            }))
        except Exception as exc:
            if "already active or being generated" in str(exc):
                raise ValueError("End the current coin discount session before creating another one.") from exc
            raise
        if not result:
            raise RuntimeError("The database did not create a discount session.")
        return result

    async def activate_discount_session(self, session_id: UUID, content_post_id: UUID) -> dict[str, Any]:
        result = result_one(await self.db.rpc("activate_coin_discount_session", {
            "p_session_id": str(session_id), "p_content_post_id": str(content_post_id),
        }))
        if not result:
            raise RuntimeError("The database did not activate the discount session.")
        return result

    async def fail_discount_session(self, session_id: UUID, content_post_id: UUID | None = None) -> None:
        await self.db.rpc("fail_coin_discount_session", {
            "p_session_id": str(session_id),
            "p_content_post_id": str(content_post_id) if content_post_id else None,
        })

    async def end_discount_session(self, session_id: UUID, admin_telegram_user_id: int) -> dict[str, Any]:
        result = result_one(await self.db.rpc("end_coin_discount_session", {
            "p_session_id": str(session_id),
            "p_admin_telegram_user_id": admin_telegram_user_id,
        }))
        if not result:
            raise RuntimeError("The database did not end the discount session.")
        return result

    async def pending_requests(self, page: int = 0, page_size: int = 20) -> list[dict[str, Any]]:
        page = max(0, min(int(page), 10_000))
        page_size = max(1, min(int(page_size), 50))
        first = page * page_size
        return result_rows(await self.db.execute(
            self.db.client.table("system_coin_topup_requests")
            .select("id,telegram_user_id,amount,payment_details,status,created_at,payment_provider,payment_transaction_id,payment_receipt_file_id,payment_receipt_storage_channel_id,payment_receipt_storage_message_id,payment_verification_status,payment_verification_details,payment_amount_etb,payment_expected_amount_etb,payment_base_amount_etb,coin_discount_percent,coin_discount_code,payment_currency,payment_transaction_at,payment_payer_name,payment_receiver_name,payment_receiver_account")
            .eq("status", "PENDING")
            .order("created_at", desc=False).range(first, first + page_size)
        ))

    async def topup_request(self, request_id: UUID) -> dict[str, Any] | None:
        return result_one(await self.db.execute(
            self.db.client.table("system_coin_topup_requests")
            .select("id,telegram_user_id,amount,payment_details,status,review_note,created_at,payment_provider,payment_transaction_id,payment_receipt_file_id,payment_receipt_storage_channel_id,payment_receipt_storage_message_id,payment_verification_status,payment_verification_details,payment_amount_etb,payment_expected_amount_etb,payment_base_amount_etb,coin_discount_percent,coin_discount_code,payment_currency,payment_transaction_at,payment_payer_name,payment_receiver_name,payment_receiver_account,payment_verification_method")
            .eq("id", str(request_id)).limit(1)
        ))

    async def decide_topup(
        self,
        request_id: UUID,
        admin_telegram_user_id: int,
        decision: str,
        review_note: str | None = None,
    ) -> dict[str, Any]:
        self._require_enabled()
        result = result_one(await self.db.rpc("decide_system_coin_topup", {
            "p_request_id": str(request_id),
            "p_admin_telegram_user_id": admin_telegram_user_id,
            "p_decision": decision,
            "p_review_note": review_note,
        }))
        if not result:
            raise RuntimeError("The database did not return the top-up decision.")
        return result
