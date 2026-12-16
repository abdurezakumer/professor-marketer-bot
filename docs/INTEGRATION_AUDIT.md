# Integration Audit

## Scope and method

- Scanned the Python application and Vercel entrypoint (`app/`, `api/`), all numbered SQL migrations, environment template, service registrations, Telegram callback/command registration, Mini App dispatcher, and existing test suite.
- Parsed 55 Python files and indexed 652 classes/functions/methods in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md). The scanner uses Python AST and string-literal RPC/table names; it cannot prove runtime behavior of reflection, framework dispatch, SQL bodies, or external providers.
- Enumerated 48 database tables and 96 SQL functions/RPCs in [Database Relationships](DATABASE_RELATIONSHIPS.md). Migrations were inspected as files; no live Supabase schema or production records were changed.
- No credential values were read from `.env` or emitted in tool output.

## Verified integration paths

- `build_application()` registers the marketing, channel-access, referral, CRM, wallet, and academic-project handlers and constructs their shared service/repository dependencies.
- Local polling starts persistent workers in `post_init`; Vercel webhook mode uses Supabase persistence and calls bounded work through the protected scheduled route instead of starting polling loops.
- Telegram webhook secret, cron bearer secret, Telegram Mini App HMAC/age check, and admin-ID allowlist are enforced at their respective entry points.
- Wallet credits and project coin debits use SQL transactions with wallet ledger rows. Referral rewards have stable payment IDs and durable retry jobs. Publishing uses atomic claims, leases, retries, and reconciliation.
- CRM and academic project flows persist customer and workflow state before sending completion notifications.

## Gaps corrected in this work

1. **Uncaught Telegram handler errors had no application-level error handler.** Registered a global handler that captures traceback and safe update context in logs, gives private users a support reference, and rate-limits administrator alerts by error area and exception type.
2. **Quotation acceptance only changed status.** It did not debit the customer's system coins. The accept callback now invokes `academic_project_pay_quoted_coins`, which locks the project and wallet, checks payment/receipt state, atomically writes the wallet debit and unique project ledger record, and marks the project PAID. If the balance is insufficient, the accepted quote remains AWAITING_PAYMENT with no debit; the customer can top up, retry coin payment, or submit an image receipt. Existing awaiting-payment quotes receive the same wallet option.
3. **Referral history did not carry the referred user ID/name, and reward history did not link ledger rows to a referred customer.** The service now joins attribution/reward IDs to CRM customer names and usernames. The referral dashboard exposes a top-five leaderboard showing Telegram name, unique successful referred customers, and net earned ETB commission only.
4. **Quoted-project referral commissions could have blocked or rolled back payment if reward processing failed.** The payment transaction enqueues a commission job; the scheduled referral worker processes and retries it independently.

## Findings intentionally not merged into runtime

- `app/referrals/eligibility.py`, `fraud_detection.py`, and `reward_engine.py` contain deterministic helpers mirrored by PostgreSQL logic and covered by unit tests. The SQL reward processor is the financial source of truth; calling a duplicate Python implementation during a debit/credit transaction could drift from the locked database rules.
- `app/referrals/analytics.py::percentage_rate` is a pure helper with unit coverage but no live caller. Current analytics percentages are produced by SQL reports. No artificial runtime dependency was added.
- `ReferralService.on_qualifying_payment_verified` is an integration method without a current generic external-order payment entrypoint. Existing supported paid events are handled by wallet and academic-project SQL workflows. Connecting it without a real source event would create a fake payment path.
- The function map flags framework-dispatched callbacks and dynamic `_dispatch_action` branches as having no direct static caller where applicable. Handler and Mini App dispatch registration were reviewed separately; these are not presumed dead code.

## Security and reliability observations

- The Supabase service-role client bypasses RLS. The bot and Mini App must continue enforcing admin/user ownership before calling privileged RPCs; the project payment RPC itself also checks the project owner.
- Financial state changes use database locks and unique ledger/payment identifiers. The new project quote debit is idempotent under concurrent callbacks because the project row is locked and PAID projects return ALREADY_PAID.
- The new project commission queue isolates a commission failure from a completed project coin debit. It requires both the corrected referral processor and the queue migration to exist.
- Receipt verification may be unavailable or inconclusive; the workflow keeps the request in manual review rather than awarding coins. Admin approval remains an explicit separate decision.
- Static/local validation cannot establish Telegram channel permissions, Check.et availability, provider-key validity, Supabase RLS/RPC grants, Vercel environment values, or cron delivery. Those remain deployment checks.

## Migrations required for the changes

- Apply [026 referral commission SQL fix](../migrations/026_fix_referral_commission_status_ambiguity.sql) if not already applied; it fixes ambiguous `status` references that left commission jobs retrying.
- Then apply [027 referral names, leaderboard, and quoted-project wallet payment](../migrations/027_referral_history_leaderboard_and_quoted_coin_payment.sql).
- The application does not run database migrations automatically. Do not deploy the updated app before the database has the RPCs and queue table from 027.

## Audit status

The code map, core workflow maps, focused integration tests, and test report are included. The local suite passes; live Supabase/provider integrations are excluded unless a dedicated test environment and credentials are configured.
