from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.academic_projects.repository import AcademicProjectRepository
from app.config import Settings
from app.referrals.service import ReferralService
from app.telegram.handlers import _telegram_error_handler, register_handlers
from app.telegram.webhook_runtime import SupabaseTelegramPersistence, process_webhook_update
from app.webadmin import MiniAppRequestHandler, _dispatch_action
from telegram import Update

pytestmark = pytest.mark.system_mock


def test_legacy_login_url_serves_admin_mini_app_in_local_and_vercel_handlers() -> None:
    from http import HTTPStatus
    from api.index import handler as VercelHandler

    local_request = MiniAppRequestHandler.__new__(MiniAppRequestHandler)
    local_request.path = "/login"
    local_response: dict[str, Any] = {}
    local_request._headers = lambda status, content_type, body, nonce=None: local_response.update(
        status=status, content_type=content_type, body=body
    )
    local_request.do_GET()

    vercel_request = VercelHandler.__new__(VercelHandler)
    vercel_request.path = "/api?path=/login"
    vercel_response: dict[str, Any] = {}
    vercel_request._respond = lambda status, content_type, body, **kwargs: vercel_response.update(
        status=status, content_type=content_type, body=body
    )
    vercel_request.do_GET()

    for response in (local_response, vercel_response):
        assert response["status"] == HTTPStatus.OK
        assert response["content_type"].startswith("text/html")
        assert b"<!doctype html>" in response["body"].lower()


class _Query:
    def __init__(self, table: str, rows: list[dict[str, Any]]) -> None:
        self.table_name = table
        self.rows = rows

    def select(self, *_: Any, **__: Any) -> _Query:
        return self

    def eq(self, *_: Any, **__: Any) -> _Query:
        return self

    def in_(self, *_: Any, **__: Any) -> _Query:
        return self

    def order(self, *_: Any, **__: Any) -> _Query:
        return self

    def range(self, *_: Any, **__: Any) -> _Query:
        return self


class _Database:
    def __init__(self, tables: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.tables = tables or {}
        self.client = self
        self.rpc_calls: list[tuple[str, dict[str, Any]]] = []

    def table(self, name: str) -> _Query:
        return _Query(name, self.tables.get(name, []))

    async def execute(self, query: _Query) -> Any:
        return SimpleNamespace(data=query.rows)

    async def rpc(self, name: str, params: dict[str, Any]) -> Any:
        self.rpc_calls.append((name, params))
        if name == "referral_top_referrers":
            return SimpleNamespace(data=[{
                "display_name": "Alex Student",
                "telegram_username": "alex_student",
                "successful_referrals": 3,
                "earnings": 250,
            }])
        return SimpleNamespace(data={"outcome": "PAID"})


@pytest.mark.asyncio
async def test_referral_history_and_rewards_resolve_referred_telegram_name() -> None:
    db = _Database({
        "referral_participants": [{"id": "participant-1"}],
        "referral_attributions": [{
            "id": "attribution-1", "campaign_id": "campaign-1", "participant_id": "participant-1",
            "referred_telegram_user_id": 987, "attributed_at": "2026-12-01T10:00:00Z",
            "qualification_status": "QUALIFIED", "qualified_at": "2026-12-02T10:00:00Z", "risk_status": "CLEAR",
        }],
        "reward_ledger": [{
            "reward_id": "reward-1", "transaction_type": "REWARD_EARNED", "amount": 25,
            "currency": "ETB", "balance_bucket": "AVAILABLE", "reason": "verified payment",
            "created_at": "2026-12-02T10:00:00Z",
        }],
        "referral_rewards": [{"id": "reward-1", "referred_telegram_user_id": 987}],
        "crm_customers": [{
            "telegram_user_id": 987, "telegram_username": "referred_user", "display_name": "Referred Customer",
        }],
    })
    service = ReferralService(db, Settings(_env_file=None))

    referrals = await service.referral_history(123)
    rewards = await service.reward_history(123)

    assert referrals[0]["referred_name"] == "Referred Customer"
    assert referrals[0]["referred_username"] == "@referred_user"
    assert rewards[0]["referred_name"] == "Referred Customer"


@pytest.mark.asyncio
async def test_leaderboard_is_wired_to_top_five_database_report() -> None:
    db = _Database()
    service = ReferralService(db, Settings(_env_file=None))

    rows = await service.top_referrers(99)

    assert rows[0]["successful_referrals"] == 3
    assert db.rpc_calls == [("referral_top_referrers", {"p_limit": 5})]


@pytest.mark.asyncio
async def test_quoted_project_payment_calls_atomic_wallet_rpc() -> None:
    db = _Database()
    repository = AcademicProjectRepository(db)

    result = await repository.pay_quoted_project_with_coins(
        "project-1", 123, Settings(_env_file=None).system_coin_topup_rate, 50, True,
    )

    assert result["outcome"] == "PAID"
    name, params = db.rpc_calls[0]
    assert name == "academic_project_pay_quoted_coins"
    assert params["p_project"] == "project-1"
    assert params["p_telegram_user_id"] == 123
    assert params["p_etb_per_coin"] == "1"


def test_application_registers_central_telegram_error_handler() -> None:
    class _Application:
        def __init__(self) -> None:
            self.handlers: list[Any] = []
            self.error_handlers: list[Any] = []

        def add_handler(self, handler: Any, group: int = 0) -> None:
            self.handlers.append((handler, group))

        def add_error_handler(self, handler: Any, block: bool = True) -> None:
            self.error_handlers.append(handler)

    application = _Application()
    register_handlers(application)  # type: ignore[arg-type]

    assert _telegram_error_handler in application.error_handlers
    assert application.handlers


def test_quoted_project_migration_locks_wallet_and_queues_commission() -> None:
    sql = (
        Path(__file__).parents[1]
        / "migrations"
        / "027_referral_history_leaderboard_and_quoted_coin_payment.sql"
    ).read_text(encoding="utf-8").lower()

    assert "for update" in sql
    assert "status = 'paid'" in sql
    assert "academic_project_id, amount, balance_after, entry_type" in sql
    assert "academic_project_coin_commission_jobs" in sql
    assert "process_verified_referral_payment" in sql


class _WebhookPersistence(SupabaseTelegramPersistence):
    def __init__(self) -> None:
        super().__init__(db=SimpleNamespace())  # type: ignore[arg-type]
        self.completed: list[int] = []
        self.failed: list[tuple[int, str]] = []

    async def claim_webhook_update(self, update_id: int, payload: dict[str, Any], lease_seconds: int = 360) -> bool:
        return True

    async def complete_webhook_update(self, update_id: int) -> None:
        self.completed.append(update_id)

    async def fail_webhook_update(self, update_id: int, error_code: str) -> None:
        self.failed.append((update_id, error_code))


class _WebhookApplication:
    def __init__(self, *, handler_error: BaseException | None = None) -> None:
        self.bot = object()
        self.persistence = _WebhookPersistence()
        self.bot_data: dict[str, Any] = {}
        self.error_handlers: list[Any] = []
        self.handler_error = handler_error
        self.persisted_users: list[set[int]] = []
        self.persistence_updates = 0

    def add_error_handler(self, callback: Any, block: bool = True) -> None:
        self.error_handlers.append(callback)

    async def process_update(self, update: Any) -> None:
        # PTB consumes callback exceptions and dispatches them to its error handlers.
        if self.handler_error:
            context = SimpleNamespace(application=self, error=self.handler_error)
            for callback in self.error_handlers:
                await callback(update, context)

    def mark_data_for_update_persistence(self, *, user_ids: set[int]) -> None:
        self.persisted_users.append(user_ids)

    async def update_persistence(self) -> None:
        self.persistence_updates += 1


@pytest.mark.asyncio
async def test_webhook_callback_failure_is_recorded_for_retry(monkeypatch: Any) -> None:
    update = SimpleNamespace(update_id=9001, effective_user=SimpleNamespace(id=123))
    monkeypatch.setattr(Update, "de_json", lambda _payload, _bot: update)
    application = _WebhookApplication(handler_error=ValueError("temporary database outage"))

    with pytest.raises(RuntimeError, match="update handler failed"):
        await process_webhook_update(application, {"update_id": 9001})  # type: ignore[arg-type]

    assert application.persistence.failed == [(9001, "RuntimeError")]
    assert application.persistence.completed == []
    assert application.persistence_updates == 0
    assert "_webhook_handler_errors" not in application.bot_data


@pytest.mark.asyncio
async def test_webhook_update_completes_when_no_callback_error(monkeypatch: Any) -> None:
    update = SimpleNamespace(update_id=9002, effective_user=SimpleNamespace(id=123))
    monkeypatch.setattr(Update, "de_json", lambda _payload, _bot: update)
    application = _WebhookApplication()

    assert await process_webhook_update(application, {"update_id": 9002})  # type: ignore[arg-type]

    assert application.persistence.completed == [9002]
    assert application.persistence.failed == []
    assert application.persisted_users == [{123}]
    assert application.persistence_updates == 1


@pytest.mark.asyncio
async def test_mini_app_provider_test_closes_request_scoped_client() -> None:
    provider = SimpleNamespace(
        test_connection=AsyncMock(return_value=SimpleNamespace(request_status=SimpleNamespace(value="SUCCEEDED"))),
        aclose=AsyncMock(),
    )
    settings = SimpleNamespace(
        active_provider=AsyncMock(return_value={"active_provider": "gemini", "active_model_id": "test-model"}),
        audit=AsyncMock(),
    )
    registry = SimpleNamespace(
        is_configured=lambda _provider: True,
        create=lambda _provider: provider,
    )
    services = {
        "content": object(),
        "settings": settings,
        "referrals": object(),
        "crm": object(),
        "wallet": object(),
        "config": Settings(_env_file=None),
        "registry": registry,
    }

    result = await _dispatch_action(services, 42, "settings.provider_test", {})

    assert result == {"ok": True, "provider": "gemini", "model_id": "test-model", "request_status": "SUCCEEDED"}
    provider.test_connection.assert_awaited_once_with("test-model")
    provider.aclose.assert_awaited_once()
