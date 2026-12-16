from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest

from app.config import Settings
from app.wallet.service import REQUIRED_TOPUP_RECEIVER_NAME, SystemCoinWalletService

pytestmark = pytest.mark.payment_mock


class _Database:
    def __init__(self, result: dict[str, object]) -> None:
        self.result = result
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def rpc(self, name: str, params: dict[str, object]) -> SimpleNamespace:
        self.calls.append((name, params))
        return SimpleNamespace(data=self.result)


class _Response:
    status_code = 200

    def json(self) -> dict[str, object]:
        return {
            "success": True,
            "code": "verified",
            "checks": {"status": "pass", "receiver": "match"},
            "data": {
                "bank": "cbe",
                "receipt": {
                    "amount": "50.00",
                    "currency": "ETB",
                    "receiver_name": REQUIRED_TOPUP_RECEIVER_NAME,
                },
            },
        }


class _Client:
    calls: list[dict[str, object]] = []

    def __init__(self, **_: object) -> None:
        pass

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def post(self, url: str, **kwargs: object) -> _Response:
        self.calls.append({"url": url, **kwargs})
        return _Response()


class _FailingClient(_Client):
    async def post(self, url: str, **kwargs: object) -> _Response:
        self.calls.append({"url": url, **kwargs})
        raise httpx.ReadTimeout("mock timeout")


@pytest.mark.asyncio
async def test_check_et_success_is_sent_to_atomic_database_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    _Client.calls.clear()
    monkeypatch.setattr("app.wallet.service.httpx.AsyncClient", _Client)
    request_id = UUID("9a3a7095-161f-4bee-818a-9b74c18a236e")
    db = _Database({
        "id": str(request_id), "status": "APPROVED", "verification_status": "VERIFIED", "balance": 50,
    })
    config = Settings(
        check_et_api_key="mock-key",
        system_coin_topup_receiver_account="1234567890",
        system_coin_topup_max_receipt_age_hours=72,
        demo_mode=False,
        _env_file=None,
    )
    service = SystemCoinWalletService(db, config)  # type: ignore[arg-type]

    result = await service.verify_topup_with_check_et(
        request_id,
        "cbe",
        Decimal("50.00"),
        "url",
        input_text="https://mbreciept.cbe.com.et/v2-hfHCxOyDix7A7nOcsLLS",
        api_idempotency_key="stable-request-key",
    )

    assert result["status"] == "APPROVED"
    assert len(_Client.calls) == 1
    call = _Client.calls[0]
    assert call["url"] == "https://api.check.et/api/v1/verify"
    assert call["headers"]["Idempotency-Key"] == "stable-request-key"  # type: ignore[index]
    payload = call["json"]  # type: ignore[assignment]
    assert payload["receipt_url"] == "https://mbreciept.cbe.com.et/v2-hfHCxOyDix7A7nOcsLLS"  # type: ignore[index]
    assert payload["expected_amount"] == 50.0  # type: ignore[index]
    assert payload["account_number"] == "1234567890"  # type: ignore[index]
    name, recorded = db.calls[0]
    assert name == "record_check_et_system_coin_topup_verification"
    assert recorded["p_expected_receiver_name"] == "Abedurazak Umer Imam"
    assert recorded["p_expected_receiver_account"] == ""
    assert recorded["p_http_status"] == 200


@pytest.mark.asyncio
async def test_missing_check_et_key_skips_network_and_keeps_manual_review() -> None:
    request_id = UUID("4b8f17a9-37f2-407a-ae98-2e64725bfb6e")
    db = _Database({"id": str(request_id), "status": "PENDING", "verification_status": "MANUAL_REVIEW"})
    service = SystemCoinWalletService(
        db, Settings(check_et_api_key="", demo_mode=False, _env_file=None),  # type: ignore[arg-type]
    )

    result = await service.verify_topup_with_check_et(
        request_id, "telebirr", Decimal("100.00"), "text", input_text="Paid successfully",
    )

    assert result["status"] == "PENDING"
    assert db.calls[0][1]["p_http_status"] == 0
    assert db.calls[0][1]["p_response"]["code"] == "api_key_not_configured"  # type: ignore[index]


@pytest.mark.asyncio
async def test_check_et_timeout_retries_then_records_manual_review(monkeypatch: pytest.MonkeyPatch) -> None:
    _FailingClient.calls.clear()
    monkeypatch.setattr("app.wallet.service.httpx.AsyncClient", _FailingClient)

    async def no_wait(_: float) -> None:
        return None

    monkeypatch.setattr("app.wallet.service.asyncio.sleep", no_wait)
    request_id = UUID("f79ee438-3c13-4f6e-8915-b418b304c534")
    db = _Database({"id": str(request_id), "status": "PENDING", "verification_status": "MANUAL_REVIEW"})
    service = SystemCoinWalletService(
        db, Settings(check_et_api_key="mock-key", demo_mode=False, _env_file=None),  # type: ignore[arg-type]
    )

    result = await service.verify_topup_with_check_et(
        request_id, "cbe", Decimal("50.00"), "text", input_text="CBE transfer receipt",
    )

    assert result["status"] == "PENDING"
    assert len(_FailingClient.calls) == 3
    assert db.calls[0][1]["p_http_status"] == 503
    assert db.calls[0][1]["p_response"]["code"] == "provider_unavailable"  # type: ignore[index]


def test_check_et_database_contract_requires_all_auto_credit_matches() -> None:
    sql = (
        Path(__file__).parents[1] / "migrations" / "022_check_et_coin_topup_verification.sql"
    ).read_text(encoding="utf-8").lower()

    for condition in (
        "verified_at_bank and bank_ok and receiver_ok and account_ok",
        "amount_etb >= req.payment_expected_amount_etb",
        "currency='etb'",
        "transaction_at >= now() - make_interval(hours => p_max_age_hours)",
        "transaction_at <= now() + interval '5 minutes'",
        "verification_ref",
    ):
        assert condition in sql
