from __future__ import annotations

import asyncio
from decimal import Decimal, ROUND_HALF_UP
import logging
import re
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.config import Settings
from app.database.client import SupabaseDatabase, result_one, result_rows

logger = logging.getLogger(__name__)
REQUIRED_TOPUP_RECEIVER_NAME = "Abedurazak Umer Imam"

class SystemCoinWalletService:
    """System coin balances and Check.et-verified top-ups with admin fallback."""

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
        input_type: str = "image",
        input_text: str | None = None,
        input_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        self._require_enabled()
        if input_type not in {"image", "pdf", "text", "url"}:
            raise ValueError("Unsupported payment receipt type.")
        if input_type in {"image", "pdf"} and not receipt_file_id:
            raise ValueError("The receipt file is missing.")
        if input_type == "image" and (not receipt_fingerprint or not re.fullmatch(r"[a-f0-9]{64}", receipt_fingerprint)):
            raise ValueError("The receipt image could not be fingerprinted.")
        if not input_fingerprint or not re.fullmatch(r"[a-f0-9]{64}", input_fingerprint):
            raise ValueError("The payment input could not be fingerprinted.")
        if input_text is not None and len(input_text) > 50_000:
            raise ValueError("Receipt text is too long.")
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
            "p_input_type": input_type,
            "p_input_text": input_text,
            "p_input_fingerprint": input_fingerprint,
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

    async def verify_topup_with_check_et(
        self,
        request_id: UUID,
        provider: str,
        expected_amount: Decimal,
        input_type: str,
        input_text: str | None = None,
        file_bytes: bytes | None = None,
        file_name: str | None = None,
        mime_type: str | None = None,
        api_idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Check a saved top-up receipt; anything not conclusively verified stays pending."""
        self._require_enabled()
        api_key = self.config.check_et_api_key.get_secret_value().strip()
        http_status = 0
        base_request_key = (api_idempotency_key or str(request_id))[:220]
        request_key = base_request_key
        response_data: dict[str, Any] = {"success": False, "code": "api_key_not_configured"}
        if api_key:
            payload: dict[str, str] = {
                "bank": provider,
                "expected_amount": str(expected_amount),
                "max_age_minutes": str(self.config.system_coin_topup_max_receipt_age_hours * 60),
                "require_receiver_match": "true",
                "client_request_id": request_key,
            }
            if provider == "cbe" and self.config.system_coin_topup_receiver_account.strip():
                payload["account_number"] = self.config.system_coin_topup_receiver_account.strip()

            files = None
            if file_bytes is not None and file_name and mime_type:
                files = {"receipt_file": (file_name[:180], file_bytes, mime_type)}
                # Check.et's multipart endpoint rejects this boolean field even
                # though its JSON endpoint accepts it. Keep receiver enforcement
                # in the database using the returned receiver check and name.
                payload.pop("require_receiver_match", None)
                if input_text:
                    payload["receipt_text"] = input_text[:50_000]
            elif input_text:
                receipt_url = self._check_et_receipt_url(input_text)
                if receipt_url:
                    payload["receipt_url"] = receipt_url
                    supplemental = input_text.strip()
                    if supplemental != receipt_url:
                        payload["receipt_text"] = supplemental[:50_000]
                else:
                    reference = input_text.strip()
                    if re.fullmatch(r"[A-Za-z0-9_-]{6,100}", reference):
                        payload["transaction_number"] = reference
                    else:
                        payload["receipt_text"] = input_text[:50_000]
            else:
                response_data = {"success": False, "code": "receipt_input_missing"}

            if files or payload.get("receipt_text") or payload.get("receipt_url") or payload.get("transaction_number"):
                async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=4.0)) as client:
                    for attempt in range(3):
                        attempt_payload = dict(payload)
                        attempt_payload["client_request_id"] = request_key
                        transport_error = False
                        try:
                            if files:
                                response = await client.post(
                                    "https://api.check.et/api/v1/verify",
                                    headers={"Authorization": f"Bearer {api_key}", "Idempotency-Key": request_key},
                                    data=attempt_payload,
                                    files=files,
                                )
                            else:
                                json_payload: dict[str, Any] = dict(attempt_payload)
                                json_payload["expected_amount"] = float(expected_amount)
                                json_payload["max_age_minutes"] = int(self.config.system_coin_topup_max_receipt_age_hours * 60)
                                json_payload["require_receiver_match"] = True
                                response = await client.post(
                                    "https://api.check.et/api/v1/verify",
                                    headers={"Authorization": f"Bearer {api_key}", "Idempotency-Key": request_key},
                                    json=json_payload,
                                )
                            http_status = response.status_code
                            parsed = response.json()
                            response_data = parsed if isinstance(parsed, dict) else {"success": False, "code": "invalid_response"}
                        except (httpx.HTTPError, ValueError) as exc:
                            transport_error = True
                            logger.info(
                                "Check.et verification attempt failed",
                                extra={"attempt": attempt + 1, "error_type": type(exc).__name__},
                            )
                            response_data = {"success": False, "code": "provider_unavailable", "retryable": True}
                            http_status = 503

                        retryable = bool(response_data.get("retryable")) or http_status in {429, 502, 503}
                        logger.info(
                            "Check.et verification response",
                            extra={"attempt": attempt + 1, "http_status": http_status, "check_code": response_data.get("code")},
                        )
                        if not retryable or attempt == 2:
                            break
                        # A returned retryable response is a new attempt, so use a
                        # fresh key. A transport exception keeps the same key above.
                        if not transport_error and (http_status in {429, 502, 503} or response_data.get("retryable")):
                            request_key = f"{base_request_key}-retry-{attempt + 1}"[:255]
                        retry_after = response_data.get("retry_after")
                        try:
                            delay = min(max(float(retry_after), 1.0), 5.0) if retry_after is not None else float(attempt + 1)
                        except (TypeError, ValueError):
                            delay = float(attempt + 1)
                        await asyncio.sleep(delay)
        try:
            result = result_one(await self.db.rpc("record_check_et_system_coin_topup_verification", {
                "p_request_id": str(request_id),
                "p_http_status": http_status,
                "p_response": response_data,
                "p_expected_receiver_name": REQUIRED_TOPUP_RECEIVER_NAME,
                # Check.et masks CBE account digits in receipt responses. The
                # receiver match check already considers the supplied account.
                "p_expected_receiver_account": "",
                "p_max_age_hours": self.config.system_coin_topup_max_receipt_age_hours,
            }))
            if not result:
                raise RuntimeError("Check.et result was not recorded.")
            return result
        except Exception as exc:
            # A missing migration or database outage must not lose the already-saved
            # request. The pending row remains available to the manual review queue.
            logger.warning("Check.et result could not be recorded", extra={"error_type": type(exc).__name__})
            return {
                "id": str(request_id), "status": "PENDING", "verification_status": "MANUAL_REVIEW",
                "verification_details": "The automatic result could not be saved; admin review is required.",
            }

    @staticmethod
    def _check_et_receipt_url(value: str) -> str | None:
        candidate = value.strip()
        if not candidate.lower().startswith("https://"):
            match = re.search(r"https://[^\s<>\"']+", candidate, flags=re.IGNORECASE)
            candidate = match.group(0).rstrip(".,;:!?)]}") if match else ""
        if len(candidate) > 2048:
            return None
        try:
            parsed = urlsplit(candidate)
            host = (parsed.hostname or "").lower().rstrip(".")
        except ValueError:
            return None
        allowed = ("cbe.com.et", "ethiotelecom.et", "telebirr.com")
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            return None
        if not any(host == domain or host.endswith("." + domain) for domain in allowed):
            return None
        return candidate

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
            .select("id,telegram_user_id,amount,payment_details,status,created_at,payment_provider,payment_transaction_id,payment_receipt_file_id,payment_receipt_storage_channel_id,payment_receipt_storage_message_id,payment_verification_status,payment_verification_details,payment_verification_method,payment_input_type,payment_check_et_verification_id,payment_amount_etb,payment_expected_amount_etb,payment_base_amount_etb,coin_discount_percent,coin_discount_code,payment_currency,payment_transaction_at,payment_payer_name,payment_receiver_name,payment_receiver_account")
            .eq("status", "PENDING")
            .order("created_at", desc=False).range(first, first + page_size)
        ))

    async def topup_request(self, request_id: UUID) -> dict[str, Any] | None:
        return result_one(await self.db.execute(
            self.db.client.table("system_coin_topup_requests")
            .select("id,telegram_user_id,amount,payment_details,status,review_note,created_at,payment_provider,payment_transaction_id,payment_receipt_file_id,payment_receipt_storage_channel_id,payment_receipt_storage_message_id,payment_verification_status,payment_verification_details,payment_amount_etb,payment_expected_amount_etb,payment_base_amount_etb,coin_discount_percent,coin_discount_code,payment_currency,payment_transaction_at,payment_payer_name,payment_receiver_name,payment_receiver_account,payment_verification_method,payment_input_type,payment_input_text,payment_check_et_verification_id")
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
