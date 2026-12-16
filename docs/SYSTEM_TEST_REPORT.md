# System Test Report

## Execution

- **Date:** 2026-12-16
- **Command:** `py -3 -m pytest -q`
- **Result:** **47 passed, 1 skipped**, exit code 0 (8.85 seconds on the final run).
- **Production data:** no Supabase migrations or production records were modified by the test run.

## Coverage exercised

- Existing unit tests cover AI content validation/provider adapters, campaign terms and reward calculations, referral state/notification rules, CRM worker retry behavior, publishing retry/reconciliation behavior, security/config validation, and migration contracts.
- New integration-focused tests cover CRM-name enrichment for referral/reward history, top-five leaderboard RPC parameter bounds, quoted-project repository→RPC wiring, global Telegram error-handler registration, and wallet/commission transaction contract markers in migration 027.
- Python source modules were parsed while generating the relationship map; 652 definitions across 55 Python files were indexed without a parse error.

## Skipped and not externally verifiable

- `tests/test_migration_and_integration.py::test_supabase_phase_one_model_catalog_is_available` was skipped because `RUN_SUPABASE_INTEGRATION=1` and a dedicated test Supabase project are required. It was intentionally not pointed at production.
- No live Telegram webhook, Mini App signature, Check.et transaction, Gemini request, Telegram channel post, or Vercel/Supabase Cron invocation was performed. Those require external credentials/accounts and could modify live state.
- Migration 027 was structurally checked in tests but was not executed against PostgreSQL. Apply it to a development Supabase database first, then exercise a test wallet/project before production deployment.

## Warnings

- Pytest-asyncio reports that `asyncio_default_fixture_loop_scope` is unset; its future default will change. Set it in `pytest.ini` when choosing the desired loop scope.
- The local Python environment reports an installed `urllib3`/`chardet` compatibility warning through `requests`.
- Three CRM retry tests trigger PTB's deprecation notice for `RetryAfter.retry_after`; the implementation handles numeric and timedelta-shaped retry values, but the installed PTB version recommends opting into `PTB_TIMEDELTA`.
- Pydantic's `model_id` protected-namespace warnings were removed by setting explicit `protected_namespaces=()` on the two affected response models.

## Conclusion

The local automated suite passes. The remaining checks are deployment/database/provider checks and should use a dedicated non-production Supabase project before the pending migrations are deployed.
