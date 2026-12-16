from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.academic_projects.repository import AcademicProjectRepository
from app.config import Settings
from app.referrals.service import ReferralService
from app.telegram.handlers import _telegram_error_handler, register_handlers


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
