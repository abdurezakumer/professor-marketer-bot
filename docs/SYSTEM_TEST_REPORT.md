# System Test Report

## Execution

- **Date:** 2026-12-16
- **Commands:** `py -3 -m pytest -v`, `py -3 -m compileall -q app api tests tools`, and `py -3 -m coverage run --source=app,api -m pytest -q`.
- **Result:** **68 passed, 1 skipped** out of 69 collected test cases. Exit code 0.
- **Warnings:** four warnings: one local `requests` dependency compatibility warning and three python-telegram-bot `RetryAfter.retry_after` deprecation warnings. The pytest-asyncio fixture-scope warning was fixed by setting `asyncio_default_fixture_loop_scope = function`.
- **Production safety:** no live Telegram, payment provider, AI provider, production Supabase project, or production financial record was accessed or changed.

## Inventory and exercised code

- The generated source map indexes **659 definitions** (618 functions/methods and 41 classes) across 55 Python files containing definitions.
- Coverage line evidence shows **109 of 618 function/method bodies entered by the tests (17.6%)**. This does not establish branch completeness or successful user workflows.
- Coverage.py measured **2,250 of 10,131 executable source statements (22.21%)** across `app/` and `api/` (reported as 22% when rounded).
- Mocked tests exercise successful OpenAI, DeepSeek, and Gemini adapter responses; selected provider failure classification; SDK client cleanup; content formatting and review; referral calculation and payout encryption helpers; publishing success and ambiguous-timeout reconciliation; CRM success, retry and uncertain delivery; admin allowlist checks; Telegram Web App signature validation; webhook persistence success/failure; Check.et request construction, timeout fallback and database recording contract; and selected project/referral repository RPC wiring.
- Migration contract tests verify numbered migration files 001–029, selected publication/referral/project RPC markers, fixed project-price consistency, explicit `search_path` and public execute revocation for `SECURITY DEFINER` functions, migration-028 per-user lease/order and receipt-registry RLS clauses, and migration-029 retry/dead-letter clauses. These are source checks, not a PostgreSQL execution test.
- `compileall` completed successfully for `app/`, `api/`, `tests/`, and `tools/`.

## Skipped and external checks

- `tests/test_migration_and_integration.py::test_supabase_phase_one_model_catalog_is_available` was skipped. It requires `RUN_SUPABASE_INTEGRATION=1`, `TEST_SUPABASE_URL`, and `TEST_SUPABASE_SERVICE_ROLE_KEY` for a dedicated non-production project. It does not read the normal `.env` file.
- Docker is installed but its engine is unavailable in this environment; `psql` is not installed and the repository has no local Supabase configuration. Migrations therefore could not be applied to disposable PostgreSQL or checked by a live catalog query.
- No staging Telegram bot/private channel, Telegram Mini App session, provider test key, Check.et test receipt, cron invocation, or Vercel deployment was used. AI/payment tests are mocked and must not be interpreted as live integration evidence.

## Results by area

| Area | Local evidence | Status |
|---|---|---|
| Telegram/webhook | Handler registration and admin guard checks; regression tests verify successful updates complete and uncaught callback errors remain retryable. Migrations 028–029 add per-user leases, ordered claims and bounded retries. | Partial; SQL migrations and concurrency/dead-letter behavior still need PostgreSQL/Telegram staging tests. No command/callback or upload E2E run. |
| Admin Mini App | HMAC signature tests cover fresh admin, tampering, duplicate fields, non-admin, expired and future timestamps. Both `/admin` and legacy `/login` return Mini App HTML in local/Vercel handler tests. Tests also verify the admin button uses Vercel's stable production hostname. | Partial; public deployment, Telegram UI actions and refresh/reopen behavior were not driven from Telegram. |
| AI providers | Mocked success for all three adapters, provider/model validation, selected failure classification and client cleanup. | Partial; model availability, failover, Amharic/calendar/CRM generation, real quotas and provider credentials unverified. |
| Marketing/publishing | Worker tests cover successful send recording, approver revalidation and ambiguous timeout reconciliation. SQL contract confirms leasing/`SKIP LOCKED`. | Partial; no live channel post, native schedule, timezone delivery or duplicate race tested against Telegram. |
| Payments/wallet | Mocked Check.et request and timeout/manual-review behavior; SQL source inspected for amount, receiver/name, currency, age and transaction-reference matching. | High impact but partial; no live database RPC, receipt image/PDF OCR, admin approval, discount transaction, concurrency/idempotency or wallet-balance integration test. |
| Referrals/payouts | Unit reward/risk/encryption tests; referral-name/leaderboard repository wiring and quote-payment RPC wiring are mocked. | Partial; commission uniqueness, withdrawal limits, encryption round-trip in DB and payout transitions need staging DB tests. |
| Academic projects | Source and SQL confirm fixed prices of 2,000 ETB for proposals and 3,000 ETB for research papers; mocked quote RPC wiring and migration contracts pass. | Partial; intake types, stored files, staff race, progress, deletion, delivery and rating workflow not exercised end-to-end. |
| CRM/workers | Mocked worker tests cover successful follow-up, retry/backoff and ambiguous delivery; source shows lease/claim recovery. | Partial; no concurrent worker, expired lease, Supabase outage or real notification test. |
| Supabase/migrations | Static inventory: 29 ordered files, 48 tables, 97 SQL functions. Static security-definer/search-path and selected RPC checks pass. | Unverified at database runtime; schema parity, function execution, RLS roles, cron/Vault grants and transaction semantics remain unknown. |
| Security | Telegram Mini App signature and application admin guards have unit tests; webhook and cron secret checks are present in source. Migration 028 adds receipt-fingerprint RLS. | Partial; no HTTP penetration test, live webhook-secret validation, Supabase role/RLS audit, private-file access test, API key rotation or fraud simulation. |
| Performance | Local suite and statement coverage recorded only. | Not measured under realistic load; no production latency, memory, concurrency, rate-limit or scheduler-backlog benchmark. |

## Verified issues fixed during this QA pass

1. **Webhook update incorrectly acknowledged after a callback exception — high reliability impact.** python-telegram-bot dispatches callback exceptions to error handlers and returns normally from `Application.process_update()`. The webhook wrapper now observes handler errors, records the update as failed and raises so the HTTP webhook is not acknowledged as successful. Success and failure regression tests pass.
2. **Same-user webhook state could race — high data-integrity impact.** Migration 028 derives the Telegram user ID from each update, serializes active claims with a unique per-user processing lease, and keeps earlier unresolved updates ahead of later ones in direct and scheduled claims. A static migration contract test passes. The SQL and actual concurrency guarantee remain unverified until applied and tested on PostgreSQL staging.
3. **Request-scoped AI SDK clients were not closed — resource-leak risk.** Gemini, OpenAI and DeepSeek providers now expose async cleanup used after generation, revision, calendar and CRM recommendation calls, and Telegram/Mini App provider connection tests. Mocked cleanup tests pass.
4. **Mini App signed data had a 24-hour replay window.** The server-side max age is now one hour; HMAC, allowlist, expiry boundary and future-time behavior are covered by unit tests. Telegram browser refresh behavior remains a staging check.
5. **Receipt fingerprint registry lacked explicit RLS.** Migration 028 enables RLS, revokes public/client-role access and grants a service-role policy. A source contract test passes; deployed grants/policies still need catalog verification.
6. **Documentation and QA commands were stale/incomplete.** Source maps and migration counts were regenerated; pytest markers, safe dedicated-test-project instructions and current local evidence are documented.
7. **A permanently failing webhook update could block that user's later messages.** Migration 029 dead-letters an update after eight failed claims, preserves the payload/error for review, and allows later user updates to proceed. The migration contract test passes; its database behavior still needs staging verification.
8. **Older Mini App links could point to `/login`, which returned 404.** The local and Vercel handlers now serve the Mini App from `/login` as well as `/admin`; the route regression test passes. The deployed URL still needs a live check.
9. **The admin button depended on a manually configured host.** It now uses Vercel's production host system variable and `/admin`, with the configured URL as fallback outside Vercel. Unit tests cover production-host precedence, fallback, and the generated button target.

## Production readiness

**Production readiness is not established by these local checks.** The source hardening is implemented and all local tests pass, but migrations 028–029 and high-risk flows were not exercised against staging. Apply migrations on a dedicated test Supabase project, verify schema/grants/RLS, concurrent same-user claims and dead-letter behavior, then run critical Telegram, payment, project, AI and scheduled-worker flows with isolated staging resources. Record those live results before processing real wallet balances, referral payouts or public marketing posts.
