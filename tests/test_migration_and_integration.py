import os
import re
from pathlib import Path

import pytest


@pytest.mark.migration_contract
def test_job_claim_is_atomic_and_ambiguous_sends_have_reconciliation_state() -> None:
    sql = (Path(__file__).parents[1] / "migrations" / "001_phase1_marketing.sql").read_text(encoding="utf-8").lower()
    assert "for update of j skip locked" in sql
    assert "status = 'reconciliation'" in sql
    assert "resolve_publication_reconciliation" in sql
    assert "error_classification" in sql
    assert "drop table" not in sql
    assert "truncate" not in sql


@pytest.mark.migration_contract
def test_all_numbered_migrations_exist_in_order() -> None:
    migration_dir = Path(__file__).parents[1] / "migrations"
    numbers = sorted(int(path.name[:3]) for path in migration_dir.glob("[0-9][0-9][0-9]_*.sql"))

    assert numbers == list(range(1, 31))


@pytest.mark.migration_contract
def test_security_definer_migrations_lock_search_path_and_revoke_public_execution() -> None:
    paths = sorted((Path(__file__).parents[1] / "migrations").glob("*.sql"))
    all_sql = "\n".join(path.read_text(encoding="utf-8") for path in paths)
    definitions = 0
    for path in paths:
        sql = path.read_text(encoding="utf-8")
        matches = list(re.finditer(
            r"create\s+or\s+replace\s+function\s+(?:public\.)?([a-z_][a-z0-9_]*)\s*\(",
            sql,
            flags=re.IGNORECASE,
        ))
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(sql)
            definition = sql[match.start():end]
            signature = definition.split("as $$", maxsplit=1)[0]
            if not re.search(r"\bsecurity\s+definer\b", signature, re.IGNORECASE):
                continue
            definitions += 1
            function_name = match.group(1)
            assert re.search(r"\bset\s+search_path\s*=", signature, re.IGNORECASE), (
                f"{path.name}: {function_name} has SECURITY DEFINER without a fixed search_path"
            )
            assert re.search(
                r"revoke\s+all\s+on\s+function\s+(?:public\.)?" + re.escape(function_name) + r"\s*\(",
                all_sql,
                re.IGNORECASE,
            ), f"{path.name}: {function_name} may retain PUBLIC execute"
    assert definitions > 0


@pytest.mark.migration_contract
def test_fixed_project_prices_match_python_and_database_logic() -> None:
    project_ui = (Path(__file__).parents[1] / "app" / "academic_projects" / "telegram.py").read_text(encoding="utf-8")
    fixed_price_migrations = [
        (Path(__file__).parents[1] / "migrations" / name).read_text(encoding="utf-8").lower()
        for name in (
            "013_staff_offers_and_fixed_coin_projects.sql",
            "014_skippable_project_intake_and_progress_updates.sql",
        )
    ]

    assert '"RESEARCH_PROPOSAL": Decimal("2000.00")' in project_ui
    assert '"RESEARCH_PAPER": Decimal("3000.00")' in project_ui
    for sql in fixed_price_migrations:
        assert re.search(r"when\s+'research_proposal'\s+then\s+2000\.00", sql)
        assert re.search(r"when\s+'research_paper'\s+then\s+3000\.00", sql)


@pytest.mark.migration_contract
def test_telegram_webhook_migration_serializes_user_updates() -> None:
    sql = (
        Path(__file__).parents[1] / "migrations" / "028_serialize_telegram_user_updates.sql"
    ).read_text(encoding="utf-8").lower()

    assert "add column if not exists telegram_user_id bigint" in sql
    assert "telegram_webhook_one_processing_update_per_user_idx" in sql
    assert "status = 'processing'" in sql
    assert "earlier_update.update_id < current_update.update_id" in sql
    assert "earlier_update.status in ('pending', 'failed', 'processing')" in sql
    assert "for update of updates skip locked" in sql
    assert "exception when unique_violation" in sql
    assert "alter table public.payment_receipt_image_claims enable row level security" in sql
    assert "create policy service_role_all on public.payment_receipt_image_claims" in sql


@pytest.mark.migration_contract
def test_failed_webhook_updates_are_dead_lettered_after_bounded_retries() -> None:
    sql = (
        Path(__file__).parents[1] / "migrations" / "029_dead_letter_failed_telegram_updates.sql"
    ).read_text(encoding="utf-8").lower()

    assert "'dead'" in sql
    assert "attempt_count >= 8 then 'dead' else 'failed'" in sql
    assert "dead_lettered_at" in sql
    assert "status = 'processing'" in sql


@pytest.mark.skipif(
    os.getenv("RUN_SUPABASE_INTEGRATION") != "1"
    or not os.getenv("TEST_SUPABASE_URL")
    or not os.getenv("TEST_SUPABASE_SERVICE_ROLE_KEY"),
    reason="requires explicit TEST_SUPABASE_URL and TEST_SUPABASE_SERVICE_ROLE_KEY for a dedicated test project",
)
@pytest.mark.live_supabase
@pytest.mark.asyncio
async def test_supabase_phase_one_model_catalog_is_available():
    from app.config import Settings
    from app.database.client import SupabaseDatabase
    from app.database.repositories import SettingsRepository

    config = Settings(
        supabase_url=os.environ["TEST_SUPABASE_URL"],
        supabase_service_role_key=os.environ["TEST_SUPABASE_SERVICE_ROLE_KEY"],
        telegram_bot_token="123:local-test-token",
        telegram_admin_ids="1",
        _env_file=None,
    )
    db = SupabaseDatabase(config)
    rows = await SettingsRepository(db, config).models()
    assert any(row["provider_key"] == "deepseek" for row in rows)

