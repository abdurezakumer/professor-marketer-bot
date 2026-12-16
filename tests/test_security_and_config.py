import hashlib
import hmac
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest

from app.config import Settings
from app.security import is_admin_update, require_admin
from app.telegram.handlers import callback_handler
from app.webadmin import validate_init_data

pytestmark = pytest.mark.security


def test_admin_allowlist_parses_commas_and_semicolons() -> None:
    settings = Settings(telegram_admin_ids="123, 456;789")
    assert settings.admin_ids == frozenset({123, 456, 789})


def test_admin_check_uses_telegram_user_id() -> None:
    assert is_admin_update(SimpleNamespace(effective_user=SimpleNamespace(id=42)), frozenset({42}))
    assert not is_admin_update(SimpleNamespace(effective_user=SimpleNamespace(id=7)), frozenset({42}))
    assert not is_admin_update(SimpleNamespace(effective_user=None), frozenset({42}))


@pytest.mark.asyncio
async def test_unauthorized_callback_is_rejected_with_alert() -> None:
    query = SimpleNamespace(answer=AsyncMock())
    update = SimpleNamespace(effective_user=SimpleNamespace(id=17), callback_query=query, effective_message=None)
    assert not await require_admin(update, frozenset({42}))
    query.answer.assert_awaited_once()
    assert query.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.asyncio
async def test_unauthorized_dashboard_callback_cannot_reach_privileged_services() -> None:
    settings = AsyncMock()
    services = {"config": Settings(telegram_admin_ids="42"), "settings": settings}
    query = SimpleNamespace(answer=AsyncMock(), data="mkt:provider")
    update = SimpleNamespace(effective_user=SimpleNamespace(id=17), callback_query=query, effective_message=None)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"services": services}))
    await callback_handler(update, context)
    query.answer.assert_awaited_once()
    settings.active_provider.assert_not_awaited()


def test_startup_requires_core_secrets_but_provider_keys_are_optional() -> None:
    settings = Settings(
        telegram_bot_token="token",
        telegram_admin_ids="42",
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="service-role",
        _env_file=None,
    )
    settings.validate_startup()
    assert not settings.provider_configured("gemini")


def test_invalid_admin_id_is_rejected() -> None:
    settings = Settings(telegram_admin_ids="abc")
    with pytest.raises(ValueError, match="TELEGRAM_ADMIN_IDS"):
        _ = settings.admin_ids


def _signed_webapp_data(bot_token: str, user_id: int, auth_date: int) -> str:
    fields = {
        "auth_date": str(auth_date),
        "query_id": "AAEAAExample",
        "user": json.dumps({"id": user_id, "first_name": "Admin"}, separators=(",", ":")),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_telegram_init_data_accepts_fresh_signed_allowlisted_admin() -> None:
    signed = _signed_webapp_data("123:token", 42, auth_date=1_800_000_000)

    assert validate_init_data(signed, "123:token", frozenset({42}), now=1_800_000_001) == 42


@pytest.mark.parametrize(
    ("auth_date", "now"),
    [(1_799_996_399, 1_800_000_000), (1_800_000_100, 1_800_000_000)],
)
def test_telegram_init_data_rejects_expired_or_future_auth(auth_date: int, now: int) -> None:
    signed = _signed_webapp_data("123:token", 42, auth_date)

    assert validate_init_data(signed, "123:token", frozenset({42}), now=now) is None


def test_telegram_init_data_is_accepted_at_one_hour_age_limit() -> None:
    signed = _signed_webapp_data("123:token", 42, auth_date=1_799_996_400)

    assert validate_init_data(signed, "123:token", frozenset({42}), now=1_800_000_000) == 42


def test_telegram_init_data_rejects_tampering_duplicate_fields_and_non_admin() -> None:
    signed = _signed_webapp_data("123:token", 42, auth_date=1_800_000_000)
    tampered = signed.replace("Admin", "Attacker")
    duplicate = signed + "&auth_date=1800000000"

    assert validate_init_data(tampered, "123:token", frozenset({42}), now=1_800_000_001) is None
    assert validate_init_data(duplicate, "123:token", frozenset({42}), now=1_800_000_001) is None
    assert validate_init_data(signed, "123:token", frozenset({7}), now=1_800_000_001) is None

