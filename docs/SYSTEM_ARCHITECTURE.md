# System Architecture

## Overview

The bot is a Python Telegram application with two runtime modes, Supabase as its durable state and job store, and a Telegram Mini App for administrators. Service and repository classes are assembled in `app/main.py`; Telegram handlers use that shared service registry. SQL migrations own financial transactions, job claims, idempotency, and database-side state transitions.

```mermaid
flowchart LR
    TG[Telegram users and admins] -->|updates| WH[api/index.py webhook]
    TG -->|long polling, local only| POL[app.main polling runtime]
    WEB[Telegram Admin Mini App] -->|signed initData| API[Admin JSON actions]
    WH --> RT[Telegram update runtime]
    POL --> H[Registered Telegram handlers]
    RT --> H
    API --> S[Application services]
    H --> S
    S --> R[Repositories and domain services]
    R --> DB[(Supabase Postgres / RPC / queues)]
    S --> EXT[Telegram Bot API · AI providers · Check.et · cron-job.org]
    DB --> JOB[Supabase Cron → protected Vercel worker]
    JOB --> WORK[Publishing · CRM · referrals · membership · draft notices]
    WORK --> DB
    WORK --> EXT
```

## Components

- **Entrypoints:** `api/index.py` serves the Mini App, protected admin actions, Telegram webhook, health check, and scheduled worker request. `app/main.py` starts local polling and long-running local workers.
- **Telegram interface:** `app/telegram/handlers.py` owns start, help, dashboard, membership, marketing controls, and the common text input router. Separate handler modules own referrals, CRM, wallet, and academic projects. Each module registers callbacks and commands with the Telegram application.
- **Admin Mini App:** `app/webadmin.py` renders the HTML application and dispatches allowlisted action names. The browser sends Telegram-signed `initData`; the server verifies its HMAC, age, and admin allowlist before reading data or dispatching mutations.
- **Services and repositories:** `app/ai`, `app/marketing`, `app/publishing`, `app/referrals`, `app/crm`, `app/wallet`, `app/academic_projects`, and `app/telegram/access.py` hold domain behavior. Supabase access is centralized through `SupabaseDatabase` and repositories, except selected admin dashboard reads.
- **Durable storage and transactions:** numbered migrations define operational tables, security policies, database RPCs, and triggers. Payment debits/credits and claim transitions are executed by PostgreSQL functions so wallet changes and ledger entries commit together.
- **External interfaces:** Telegram Bot API sends updates and files; Gemini/OpenAI/DeepSeek produce structured content; Check.et may verify wallet receipts; cron-job.org can trigger a protected worker URL; Telethon is optional for Telegram-native channel scheduling.
- **Logging and failures:** structured Python logs go to process output. Handler-level recovery is supplemented by a global Telegram update error handler that logs a traceback, returns a safe reference code, and rate-limits administrator alerts by error type and handler route.

## Runtime modes

### Local polling

`app.main.main()` builds the application, validates configuration, registers handlers, and starts polling. `post_init()` verifies bot identity, configures commands, and starts publishing, referral, CRM, and project-expiry workers. `post_shutdown()` stops and awaits them.

### Vercel webhook and one-shot worker

`api/index.py` verifies Telegram's webhook secret and passes updates to `process_webhook_update`. `SupabaseTelegramPersistence` claims update IDs, persists per-user state, and marks successful updates complete. Migration 028 derives the Telegram user ID for each update, gives that user at most one active update lease, and drains that user's older pending updates before later ones. Migration 029 moves an update to a retained `DEAD` state after eight failures so a permanently broken update cannot block that user's queue indefinitely. The scheduled route requires `Authorization: Bearer <CRON_SECRET>` and invokes bounded, one-shot processing for due webhook updates, membership checks, draft notices, referral commissions/lifecycle, channel publishing, and CRM follow-ups. Webhook mode does not start persistent polling workers.

### Mini App

The `/admin` page is served by the same Vercel function. Each POST must include a valid Telegram Web App `initData` payload. The verified Telegram ID must be in `TELEGRAM_ADMIN_IDS`; action names are explicitly dispatched by `_dispatch_action`. The Mini App cannot use Telegram callbacks as its authentication source.

### HTTP route inventory

| Method | Path | Handler and protection |
|---|---|---|
| GET | `/`, `/admin`, `/admin/` | Serve landing or Admin Mini App HTML. |
| HEAD | `/`, `/admin`, `/admin/` | HTML availability check; no data action. |
| GET | `/healthz` | Lightweight process health response. |
| GET | `/api/cron/run` | Run scheduled tasks only with the `CRON_SECRET` bearer token. |
| POST | `/api/telegram/webhook` | Telegram updates only with the configured Telegram webhook secret header. |
| POST | `/api/admin/dashboard` | Mini App overview; requires fresh, signed `initData` for an allowlisted admin. |
| POST | `/api/admin/action` | Mini App action dispatcher; requires the same signed admin identity and an allowlisted action. |

## Configuration contract

`app/config.py::Settings` reads `.env` locally and the corresponding environment variables in deployment; [`.env.example`](../.env.example) is the complete editable key list. Telegram tokens, webhook/cron secrets, Supabase service-role key, provider keys, Check.et key, payout-encryption key, and Telegram API hash are typed as `SecretStr`. Admin IDs, channel specifications, coin conversion, URLs, timezone, retry policy, provider defaults, referral policy, and `DEMO_MODE` are parsed and validated before local polling starts.

Configuration groups:

- Telegram identity and access: bot token, admin IDs, target/discussion/required channels, and private project/media storage channel IDs.
- Supabase: project URL and service-role key.
- AI: Gemini/OpenAI/DeepSeek keys, default provider/model, timeout/token and alternative limits, and optional image-generation settings.
- Payments and referrals: Check.et key, CBE/Telebirr receiver accounts, ETB-per-coin rate, receipt age, reward/risk limits, and stable Fernet payout key.
- Hosting: Mini App and webhook URLs, webhook secret, cron secret, optional cron-job.org API key, deployment mode, local HTTP server settings, and timezone.
- Worker behavior: polling interval, batch size, maximum publish attempts, and publication lease timeout.

## External dependency boundaries

| Integration | Entry point | Durable state / recovery |
|---|---|---|
| Telegram webhook | `api/index.py` → `process_webhook_update` | Supabase update claim, deduplication, retry state |
| Channel publishing | admin approval/schedule → `PublishingWorker` | PostgreSQL jobs, leases, publication rows, reconciliation state |
| Telegram-native scheduling | admin schedule action → `publishing.telegram_native` | Telegram queue plus database reconciliation record |
| Wallet payment | receipt handler → `SystemCoinWalletService` → SQL RPC | Wallet, top-up request, receipt claims, ledger; inconclusive checks stay for review |
| Referral rewards | verified top-up/project payment → referral processor | Referral reward ledger and retryable commission jobs |
| CRM follow-up | order / feedback workflows → `CRMFollowupWorker` | Claimable follow-up queue, contact preferences, retry/reconciliation status |
| Project delivery | user intake → quote/payment/assignment → staff/QC/delivery | Project row, events, files, offers, payment ledger, expiry queue, ratings |
| AI | `ContentGenerator` / `CalendarPlanner` / CRM recommendations | Provider/model selection in Supabase; usage records; drafts remain pending approval |

## Design constraints

- Database migrations are applied manually; application startup never migrates production.
- A Supabase service-role key bypasses row-level security. Application authorization checks therefore remain mandatory on every admin/user action.
- Vercel requests are bounded and stateless; queues and user conversation state belong in Supabase, not process memory.
- Telegram timeouts can mean a send succeeded without the response reaching the bot. Publishing and messaging workflows preserve reconciliation states instead of blindly resending where duplication would be harmful.
- Live provider availability, Supabase permissions, Telegram channel permissions, and deployment variables cannot be proven by static source inspection; see the integration audit and test report.
