# Complete QA Report

**Project:** Professor Marketer Telegram Bot  
**Audit date:** 2026-12-16  
**Result:** **Source hardening is complete; production readiness still requires staging verification.**  
**Scope:** Static architecture/code/migration review plus local mocked and contract regression tests. No production database, real payment, live AI quota, or marketing post was touched.

## Executive result

The implementation contains the documented Telegram webhook and polling entry points, Supabase-backed state and queues, Telegram Admin Mini App, AI adapters, payment/referral services, project workflow, publishing and CRM workers. The local regression suite passes. The audit also found and fixed a webhook acknowledgement bug and request-scoped AI HTTP client leaks.

This does not establish the whole service as production-ready. Migration 028 adds per-user webhook leases and ordered queue claims, but it has not been applied or executed against an isolated PostgreSQL/Supabase instance. Until that migration is applied, the deployed database still has the prior race. Live Telegram/provider paths were also not exercised. Keep real wallet credits, payouts, and public publishing out of the QA claim until staging evidence exists.

## Architecture discovery and documentation comparison

Reviewed `README.md`, `docs/SYSTEM_ARCHITECTURE.md`, `docs/FUNCTION_RELATIONSHIP_MAP.md`, `docs/WORKFLOW_MAP.md`, `docs/DATABASE_RELATIONSHIPS.md`, `docs/INTEGRATION_AUDIT.md`, and `docs/SYSTEM_TEST_REPORT.md` against `api/index.py`, `app/main.py`, domain modules, handler registration, and migrations 001–029.

- The code matches the main documented shape: `api/index.py` routes the Telegram webhook, Admin Mini App, health endpoint and protected scheduled runtime; `app/main.py` builds the shared service graph and local polling runtime.
- Webhook mode uses Supabase for per-user Telegram conversation state and durable update claims. Polling mode instead starts long-running publishing, referral, CRM, and draft-notice workers.
- The Mini App validates signed Telegram `initData` and checks the Telegram administrator allowlist before dashboard or action dispatch. The HTML action dispatcher is an allowlist, and source review found DOM `textContent` rendering rather than dynamic HTML injection for API values.
- Supabase migrations are manual. Application startup does not apply them. SQL files describe 48 tables and 97 functions/RPCs; this cannot prove that a deployed database has those objects or grants.
- The generated function map was refreshed from the current Python source. Inventory is 659 definitions: 618 functions/methods and 41 classes across 55 Python files containing definitions.
- The previous `SYSTEM_TEST_REPORT.md` had an outdated 47-pass result and described only earlier tests. It has been replaced with current execution evidence. Architecture/workflow documents now describe per-user serialization as a migration-028 behavior.
- The architecture says work is bounded per scheduled request, which matches the one-shot worker structure, but does not imply that separate Vercel invocations cannot overlap. Migration 028 supplies a separate per-user claim for webhook state; it still needs staging concurrency tests.

## Test execution and counts

| Measure | Result |
|---|---:|
| Collected pytest cases | 69 |
| Passed | 68 |
| Failed | 0 |
| Skipped | 1 |
| Functions/methods discovered | 618 |
| Function/method bodies entered during the suite | 109 (17.6%) |
| Executable source statements covered in `app/` and `api/` | 2,250 / 10,131 (22.21%; 22% rounded by Coverage.py) |

**Commands:** `py -3 -m pytest -v` and coverage run `py -3 -m coverage run --source=app,api ... -m pytest -q`. The single skip is the opt-in Supabase model-catalog integration test; it requires `RUN_SUPABASE_INTEGRATION=1` plus `TEST_SUPABASE_URL` and `TEST_SUPABASE_SERVICE_ROLE_KEY`. The test explicitly disables loading the normal `.env` file.

Function-body counts show whether at least one body line was reached; they do not prove branch completeness or successful user-visible workflows. Statement coverage remains limited for a 618-function codebase. Static migration checks are not PostgreSQL execution tests.

### Existing regression suite evidence

- AI adapter mocks cover a successful response for Gemini, OpenAI, and DeepSeek; OpenAI rate-limit classification; missing keys and provider/model mismatch.
- Content tests cover JSON/schema validation, HTML escaping/tag balancing, Telegram message size handling, and content review checks.
- Publishing worker mocks cover a normal publish, approval-allowlist revalidation, and timeout ambiguity entering reconciliation.
- CRM worker mocks cover successful message recording, Telegram rate-limit backoff, and uncertain send reconciliation.
- Referral unit tests cover attribution parsing, eligibility, reward calculations/caps, deterministic risk rules, payout encryption/masking, and analytics edge cases.
- Security tests cover Telegram user ID admin checks, rejection of unauthorized callbacks before privileged calls, configuration checks, and signed Mini App `initData` acceptance/rejection.
- New tests cover webhook update completion/failure state, provider client cleanup, Check.et request construction and timeout fallback, selected project/referral RPC wiring, migration numbering, and SQL security markers.

## Area-by-area assessment

| Area | Verified locally | Not established |
|---|---|---|
| **Telegram commands/callbacks** | Registration is visible in handler setup. Unauthorized generic admin callback access is tested. Webhook success and uncaught-handler-failure persistence are regression-tested. | `/start`, `/help`, `/admin`, wallet/project/referral menus, all inline callbacks, pagination, text state, media/PDF/image uploads, edit/reply behavior, Telegram responses, and end-to-end user isolation were not driven through a Telegram staging bot. |
| **Admin Mini App** | HMAC tests cover fresh allowlisted admin, tampered input, duplicate fields, non-admin ID, expired input, and future auth time. Action dispatch uses an allowlisted Python dispatcher. Both `/admin` and the legacy `/login` path render the Mini App in local and Vercel handlers. | No actual Telegram Web App `initData`, browser session, frontend button/API action matrix, expired in-browser session, or Mini App upload workflow was exercised. |
| **AI engine** | Mocked adapter success for all three providers; selected failure classification and key/model validation. SDK clients are now closed. | No real API key/model access, quota, Gemini failure mapping, all-provider timeout/invalid-model scenarios, switching config from Supabase, Amharic generation, repair attempt, calendar generation, CRM recommendations, or image generation E2E. |
| **Marketing/publishing** | Publishing worker success/reconciliation mocks and SQL claim/recovery markers. Code review confirms approval checks before worker send and separate native scheduling code. | No draft→approval→schedule→publish→analytics run, private staging channel, Telegram send, duplicate-send concurrency, native scheduled message confirmation, or timezone comparison. Never publish to the real channel as a test. |
| **Payments/wallet** | Mocked Check.et URL request checks forwarded amount, receipt URL, CBE receiver account, idempotency header, and DB recorder RPC. Timeout is retried and left for manual review. SQL source checks amount, currency, receiver, name, age and reference requirements. | No Check.et live receipt, image/PDF extraction, database credit, manual approve/reject, duplicate race, discount snapshot/expiry, wallet balance/ledger transaction, fixed charge, or quotation charge against staging Postgres. No live payment was made. |
| **Referrals and payouts** | Unit calculation/eligibility/encryption tests; mocked referred-name, top-five report and quote-payment repository wiring. | No commission transaction/unique constraint exercise, retries through real SQL, reward-after-top-up concurrency, withdrawal reserve/limit, admin payout transition, decrypt authorization, or payout was exercised in a database. |
| **Academic projects** | Source and SQL each encode proposal at **2,000 ETB** and research paper at **3,000 ETB**. The quoted coin payment repository call and migration lock/ledger markers are tested. | Other project types, all intake prompts, skip tracking, real file storage/retrieval, user deletion, seven-day worker notices, payment, simultaneous staff acceptance, progress/QC/delivery, and ratings were not tested E2E. |
| **CRM/workers** | Mocked follow-up success, retry/backoff and ambiguous-send handling. SQL has due-job leases and `SKIP LOCKED` claim patterns. | No Supabase disconnect, crash/timeout halfway through a real batch, two worker processes, expired lease recovery, queue age monitoring, cron delivery, or long-run memory use was measured. |
| **Supabase/migrations** | 001–029 files exist in order; static inventory finds 48 tables and 97 SQL functions. Contract tests check `SECURITY DEFINER` functions for explicit `search_path` and public execute revocation. Reviewed transaction/claim design in payment, referral, project, publishing and queue SQL. | No migration was applied to disposable PostgreSQL, no actual schema/catalog comparison, function call, FK/trigger behavior, Vault lookup, RLS role test, index plan, cron invocation, rollback, or concurrent transaction test. |
| **Security** | Admin allowlist and signed data helpers have unit tests; webhook and worker route source checks their configured shared secrets. Sensitive setting names were inspected without printing values; `.env` is ignored and not tracked. | No HTTP penetration test, live Telegram webhook secret validation, Supabase role impersonation, private file URL/access test, CRON endpoint request test, API key rotation, or fraud simulation. No broad claim of “no vulnerabilities” is warranted. |
| **Performance** | Local mocked and contract suites complete successfully. Request-scoped AI client resource leak was fixed. | No real Telegram/API latency, Mini App response, database query plan, memory, concurrent load, Vercel timeout, scheduler backlog, or cost/quota benchmark. |

## Findings and fixes

### Fixed

| Severity | Location | Expected | Actual before fix | Root cause and change | Regression evidence |
|---|---|---|---|---|---|
| High reliability | `app/telegram/webhook_runtime.py::process_webhook_update` | A callback failure must leave the durable update retryable. | PTB catches handler exceptions, dispatches them to configured error handlers, then returns normally; wrapper could persist state and mark the update processed. | Added a webhook error observer. If PTB reported a handler exception, the wrapper now records `FAILED` and raises so the HTTP webhook is not acknowledged as a successful update. | `test_webhook_callback_failure_is_recorded_for_retry` and success counterpart pass. |
| High data integrity | Migration 028, `telegram_webhook_updates` | Updates for one Telegram user must not mutate the same conversation state concurrently. | Claims were per update ID only, so overlapping Vercel requests could load and overwrite the same state. | Migration 028 derives the sender ID, enforces one active processing lease per user, and leaves earlier unresolved updates ahead of later ones. | Static migration-contract test passes; PostgreSQL concurrency behavior still needs staging execution. |
| High reliability | Migration 029, `fail_telegram_webhook_update` | A permanently failing update should not prevent later user messages from processing forever. | Failed updates had no retry ceiling and remained ahead of all later updates for that user. | After eight failed attempts, migration 029 retains the update as `DEAD` with its error code and timestamp; later updates can proceed. | Static migration-contract test passes; retry/dead-letter behavior still needs PostgreSQL staging execution. |
| Medium operations | `app/ai/providers/*.py`, `app/ai/content_generator.py`, `app/marketing/calendar.py`, `app/crm/recommendations.py`, provider-test paths | SDK clients created per request should release their HTTP transports. | Request-scoped OpenAI/Gemini clients had no cleanup on success or error. | Added provider `aclose()` methods and cleanup calls in generation, revision, calendar, CRM and provider test flows. Cleanup errors are safely logged. | Provider adapter client-close test and Mini App provider-test mock pass. |
| Medium security | `app/webadmin.py::INIT_DATA_MAX_AGE_SECONDS` | Signed Mini App admin data should have a short replay window. | Valid signed `initData` could be replayed for up to 24 hours. | Reduced max age to one hour; retained HMAC/allowlist/future-time checks. | Fresh, expired-boundary, too-old and future-time tests pass. |
| Low defense-in-depth | Migration 028, `payment_receipt_image_claims` | Private receipt fingerprint data should be protected by RLS as well as grants. | Earlier migration revoked client-role privileges but did not enable RLS. | Migration 028 enables RLS, revokes public/client-role access and installs a service-role policy. | Static migration-contract test passes; deployed policy still needs staging verification. |
| Medium availability | `api/index.py`, `app/webadmin.py` | Current and previously configured Mini App URLs should both open the admin screen. | The handler served `/admin` but returned 404 for the older `/login` URL. | Added `/login` as a backwards-compatible alias in Vercel and local handlers. | Focused route test passes for both handlers; the deployed public URL still needs verification. |
| High availability | `app/config.py::admin_mini_app_url`, `app/telegram/handlers.py::_admin_dashboard_keyboard` | The Telegram Web App button should target the project's production domain without depending on a manually copied URL. | The button used the configured `TELEGRAM_WEBAPP_URL` verbatim, so a stale URL could point to a removed login path or unrelated host. | Vercel runtime now derives the production origin from `VERCEL_PROJECT_PRODUCTION_URL` (then `VERCEL_URL`) and points to `/admin`; the configured URL remains the local/non-Vercel fallback. | Tests verify stable production-host precedence, fallback, and the generated admin button URL. |
| Low documentation | `docs/FUNCTION_RELATIONSHIP_MAP.md`, `docs/SYSTEM_TEST_REPORT.md`, `pytest.ini`, README | Inventory and QA instructions should describe the current code/tests. | Function inventory and test report lagged behind implementation; test categories/async scope were not declared. | Regenerated maps; documented markers and safe live-Supabase opt-in; refreshed execution report. | Map generator and full test suite run successfully. |

### Remaining production blockers

| Severity | Location | Expected | Actual / root cause | Required follow-up |
|---|---|---|---|---|
| **High release blocker** | Migrations 001–029 / Supabase project | The deployed schema must match the migration chain, including migrations 028 and 029. | Only source files were reviewed; no staging catalog or live RPC was available. Migrations 028–029 have not been executed against PostgreSQL, so SQL syntax, grants, index behavior, retry limits and concurrency are not runtime-verified. | Apply/verify migrations on a separate test Supabase project and run transaction, RLS, trigger, RPC, worker, same-user concurrency and dead-letter tests there. Never use production for these tests. |
| **High integration evidence** | Telegram, wallet, projects, providers and scheduled workers | Critical customer workflows should be verified against isolated staging services. | Local tests are mocked or source-contract checks; no staging Telegram bot, Mini App, file channel, AI/provider request, top-up, payout, project delivery, or scheduled invocation was exercised. | Run an isolated staging checklist with test-only accounts, a private channel and non-settling payment evidence before processing real balances or publishing publicly. |
| Medium security | `app/webadmin.py::INIT_DATA_MAX_AGE_SECONDS` | Admin auth data should have a suitably short replay lifetime. | Signed Telegram `initData` now expires after one hour, with HMAC, allowlist, expired-boundary and future-time checks covered locally. Browser refresh/reopen behavior was not tested in Telegram staging. | Verify the Mini App refresh/reopen flow on staging and retain the one-hour server-side limit. |
| Low defense-in-depth | `migrations/028_serialize_telegram_user_updates.sql::payment_receipt_image_claims` | Sensitive/backend-only receipt fingerprint registry should have RLS enabled. | Migration 028 enables RLS and grants access only to `service_role`; actual deployed role behavior remains unverified. | Verify table policies and role privileges in staging after applying migration 028. |
| Medium reliability evidence | Tests and integration setup | High-risk financial and customer workflows should have useful branch/integration coverage. | 109/618 function bodies are entered by local tests, and statement coverage is 22.21%; most Telegram callbacks/repositories have no direct or live integration coverage. | Expand isolated DB/Telegram E2E suite with no production credentials or side effects. |

## Database and worker review

- Migration files are numbered continuously 001–029; no migration was applied or modified against a live database during this audit.
- Claim/retry SQL uses `FOR UPDATE SKIP LOCKED` and leases in publishing, webhook drain, CRM follow-ups, project expiry notices, and commission queues. This is source-level evidence only; crash recovery and two-worker exclusion were not exercised against PostgreSQL.
- Wallet credit and project coin payment functions use row locks/ledger rows in SQL source. The tests do not establish those transactions behave correctly in the deployed schema under concurrent requests.
- Migration 028 enables RLS on `payment_receipt_image_claims` and adds a service-role-only policy. The deployed policy and effective role grants remain unverified until staging catalog checks are run.
- Supabase Cron/Vault objects and secrets, worker endpoint reachability, batch duration, and alerting were not checked. Scheduled runtime currently catches/logs failures for individual subsystems and can still return an overall response; operational monitoring must inspect those logs/queue backlogs.

## External credentials and staging dependencies

Live tests require dedicated, disposable resources separate from the currently deployed system:

- A dedicated Supabase test project with migrations applied, exposed to the opt-in test only as `TEST_SUPABASE_URL` and `TEST_SUPABASE_SERVICE_ROLE_KEY`.
- A separate Telegram staging bot, private test channel, private file-storage channel and Telegram Web App launch path. Tests must never point publish actions at the real marketing channel.
- Mocked or provider-owned sandbox credentials for Gemini, OpenAI, DeepSeek and Check.et. Real generation tests must have safe quotas; payment tests must use non-settling sandbox receipts only.
- A staging Vercel deployment and test cron/Vault configuration to verify webhook and bounded-worker HTTP behavior.

Production environment secret values were not printed in this report. No real payment, payout, post, migration, or balance mutation was performed.

## Readiness decision

**Do not declare the bot production-ready based on this audit alone.** The local suite is green and source now contains per-user webhook serialization, bounded retries/dead lettering, a one-hour Mini App auth limit, and receipt-fingerprint RLS hardening. However, migrations 028–029 and all high-risk flows still require isolated staging verification; deployed database parity is unknown. Apply both migrations on staging, exercise same-user concurrency, retry/dead-letter behavior, and critical Telegram/payment/project/worker workflows, then record separate mocked versus live evidence before processing real wallet balances, referral payouts, or public marketing posts.
