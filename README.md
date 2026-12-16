# Professor Marketer Telegram Bot

A Telegram bot with role-aware user and admin Mini Apps, backed by Supabase and deployed on Vercel. Telegram webhooks handle live user and admin actions. Supabase stores durable state and schedules the background worker; Vercel runs one bounded worker request at a time. There is no always-on VM and no Vercel Cron job.

## Payment and referral features

`DEMO_MODE=false` enables system coin top-ups and admin approval, project quotations and manual payment confirmation, and referral earnings. For CBE and Telebirr coin top-ups, users can submit a receipt photo/PDF, SMS text, transaction reference, or bank receipt URL. When `CHECK_ET_API_KEY` is configured, Check.et checks the payment receiver, ETB amount, completion status, and 72-hour age limit; only a fully matched result credits coins automatically. Any API error, mismatch, duplicate, or incomplete receipt stays pending for admin review. Receipt evidence is stored in the private Telegram file channel and copied into an admin chat when opened. A customer can pay an accepted project quotation from system coins; if the balance is short, they can top up or submit an image receipt for manual review. Fixed-price project charges are also deducted from system coins. `DEMO_MODE=true` blocks new top-ups, project quotations, and referral reward accrual. It still allows users to withdraw already credited commission through the CBE payout flow and admins to review and record those manual transfers. Vercel Hobby is restricted to personal, noncommercial use; use a commercial-eligible deployment plan before accepting payments or making payouts.

## Features

- Role-based Telegram Mini Apps for user projects, wallet, referral rewards, CBE payout management, and the admin workspace. Telegram signed `initData` authenticates each account; no separate admin web password is used.
- Gemini, OpenAI, and DeepSeek adapters with provider/model settings stored in Supabase. API keys stay in server environment variables.
- Every generated post requires administrator approval. Supabase stores scheduled jobs and publishing attempts. Ambiguous Telegram send results pause for reconciliation instead of risking duplicate posts.
- Customer dashboard with Wallet, Start Writing, My Files, Referrals, language settings, and help. Academic project drafts and files persist in Supabase.
- CRM follow-ups, queued Telegram updates, pending membership checks, and channel publishing are processed by the one-shot worker invoked on a Supabase Cron schedule.
- CBE and Telebirr coin top-ups accept receipt photos, PDFs, SMS/reference text, or bank receipt links. Check.et automatically verifies the payment when `CHECK_ET_API_KEY` is configured; only a completed ETB transfer to `Abedurazak Umer Imam`, for at least the discounted amount due and within 72 hours, is auto-credited. If verification fails or is inconclusive, admins can open the stored evidence and approve or reject the pending request. Duplicate input fingerprints and the shared receipt-image registry prevent receipt reuse.
- The admin Mini App can create one active coin discount at a time. Creating it generates a unique promo code and one AI-written Telegram promotion draft for review; users can enter the code before submitting a top-up receipt, and ending the session stops new uses while preserving the discount on already-submitted receipts.
- Accepted academic-project quotations can be paid atomically from system coins. Customers with an insufficient balance can top up or use the manual image-receipt review flow; receipts are copied to the private project storage channel for admin review. Successful coin payments queue their referral commission for retry-safe processing.
- AI-generated Telegram posts use polished, safe HTML and can receive a related Gemini image when `GEMINI_IMAGE_GENERATION_ENABLED=true`. Image generation is disabled by default because the Gemini image endpoint uses separate image-generation quota and may be paid. Generated images are archived privately in `TELEGRAM_MEDIA_STORAGE_CHANNEL_ID`; when unset, the project storage channel is reused. The bot must be an administrator in that private channel. Set `GEMINI_IMAGE_MODEL_ID` if your Gemini key uses a different image model.
- Academic project uploads are copied into a private Telegram storage channel. Intake offers academic-level buttons, lets customers explicitly skip individual fields or files, and marks skipped items in yellow before submission. Text and file submissions return a fresh message with the inline project keyboard. Admins and assigned staff choose files to copy into their private chat. Admins register staff from the dashboard and can offer one project to several staff; the first to accept gets it. Research proposals cost 2,000 ETB and research papers cost 3,000 ETB, charged from system coins at the configured ETB-per-coin rate when submitted. Both admins and assigned staff can post detailed progress notes; customers receive the note with a completion bar.

## System documentation

- [System architecture](docs/SYSTEM_ARCHITECTURE.md)
- [Function relationship map](docs/FUNCTION_RELATIONSHIP_MAP.md) (generated by `tools/generate_system_maps.py`)
- [Complete workflow map](docs/WORKFLOW_MAP.md)
- [Database relationships](docs/DATABASE_RELATIONSHIPS.md)
- [Integration audit](docs/INTEGRATION_AUDIT.md)
- [System test report](docs/SYSTEM_TEST_REPORT.md)
- [Complete QA report](docs/COMPLETE_QA_REPORT.md)

## Supabase setup

1. Create the Supabase project and apply outstanding migrations in numerical order. Migration 010 enables the durable Telegram webhook queue. Migration 011 adds the Supabase Cron trigger for the Vercel worker. Migration 012 adds project-type-specific submission requirements. Migration 013 adds project staff offers and fixed-price coin payments. Migration 014 adds academic-level choices, explicit skipped-field tracking, and the corresponding submission checks. Migration 015 deletes abandoned draft projects after seven days of inactivity, using Supabase Cron hourly. Migration 016 adds CBE receipt data and checks. Migration 017 requires image-backed manual top-up receipts and creates a shared registry to prevent exact image reuse. Migration 018 adds image-only receipt submission and manual approval or rejection for external project quotations. Migration 019 refreshes the Gemini model catalog and switches retired Gemini 2.5 selections to Gemini 3.5 Flash-Lite. Migration 020 adds Telegram-native channel scheduling so approved posts can be scheduled without a Vercel Cron trigger. Migration 021 adds admin-managed coin discount sessions and discounted ETB snapshots on top-up receipts. Migration 022 enables Check.et verification for top-ups, accepts image/PDF/SMS/reference/link evidence, and keeps inconclusive requests in the admin review queue. Migration 023 awards referral commission after approved coin top-ups, limits Birr withdrawals to earned commission, adds web and map project types, and stores customer ratings for project staff. Migration 024 queues six-day draft reminders, sends expiry notices through the scheduled worker, and adds user-owned draft deletion. Migration 025 processes top-up referral commissions asynchronously so reward processing cannot block coin credit. Migration 026 fixes the referral SQL status-name ambiguity that prevented commission jobs from completing. Migration 027 adds referred-user names to referral histories, a top-five commission leaderboard, quoted-project coin payments, and retryable referral commissions for those payments. Migration 028 serializes webhook processing per Telegram user and enables RLS for receipt fingerprints. Migration 029 dead-letters updates after eight failed attempts so one broken update cannot block that user's queue indefinitely. Migration 030 adds encrypted CBE-only referral payout profiles, hashed withdrawal passwords, and database-backed password lockout. If the deployment is receiving updates, pause webhook intake and wait for active webhook requests to finish before applying migration 028; keep intake paused until migration 029 also succeeds. The application keeps using the migration-010 RPC signatures, so deploying the code before migrations 028–029 does not break webhook requests, but serialization and dead-lettering are active only after both migrations are applied.

   Draft expiry deletes the project and its database records, including file references. Telegram storage-channel copies are separate messages and cannot be deleted by this database job; the Telegram Bot API only permits message deletion within 48 hours.
2. In Supabase Dashboard → Vault, add two secrets:

   - `vercel_app_url` = the production base URL, for example `https://professor-marketer-bot.vercel.app` (no path)
   - `vercel_cron_secret` = the same strong random value configured as `CRON_SECRET` in Vercel

3. In Supabase Dashboard → Integrations → Cron, confirm `vercel-scheduled-runtime` runs once per minute. Monitor failures there and inspect the Vercel function logs for worker errors. The trigger is a protected HTTP request from Supabase `pg_net` to `/api/cron/run`.

The migration is safe to apply before adding the Vault values; it will not trigger requests until both secrets exist. Rotate the two copies of `CRON_SECRET` together if it changes.

If you use Vercel Cron, `/api/cron/run` requires `CRON_SECRET` and its matching Supabase Vault secret. Channel scheduling also supports Telegram's server-side scheduled-message queue and does not need Cron. For that path, set `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from [my.telegram.org](https://my.telegram.org) in Vercel; the bot token and channel admin permissions are still required. The Telegram app credentials are separate from `TELEGRAM_BOT_TOKEN`. Apply migration 020 before enabling native scheduling. The bot's **Schedule** button opens an inline calendar followed by time buttons; scheduling uses the marketing strategy timezone. If both native Telegram credentials and the worker trigger are configured, channel posts use Telegram's native queue. Telegram's API lets bots enqueue a scheduled message but restricts schedule-history and deletion methods to user accounts, so a queued post cannot be cancelled through the bot. After its scheduled time, an admin checks the channel and confirms delivery in the bot or Mini App; this updates the database record.

To use cron-job.org instead of Vercel or Supabase Cron, set `CRON_JOB_ORG_API_KEY` in Vercel. Keep `CRON_SECRET` set too; the app configures a protected GET request to `/api/cron/run` with an `Authorization: Bearer ...` header and a one-minute schedule. In the admin Mini App, open **System Status → Connect cron-job.org**. This creates the job once, or updates the matching job on later setup clicks. The API key stays in Vercel. The same setup is available from the bot's administrator System Status menu. Once cron-job.org confirms it is running, disable only Supabase's `vercel-scheduled-runtime` job if you previously enabled migration 011; keep other Supabase jobs, such as project-draft expiry, enabled.

## Vercel deployment

Connect the repository to the Vercel project or deploy it with the Vercel CLI. Set these Production environment variables in Vercel:

```dotenv
TELEGRAM_BOT_TOKEN=...
TELEGRAM_API_ID=... # optional; enables Telegram server-side post scheduling
TELEGRAM_API_HASH=... # optional; use with TELEGRAM_API_ID
TELEGRAM_ADMIN_IDS=123456789
TELEGRAM_CHANNEL_ID=@your_channel
TELEGRAM_PROJECT_STORAGE_CHANNEL_ID=-1001234567890
SYSTEM_COIN_TOPUP_ETB_PER_COIN=1
SYSTEM_COIN_TOPUP_RECEIVER_ACCOUNT=your-cbe-receiving-account
SYSTEM_COIN_TOPUP_TELEBIRR_RECEIVER_ACCOUNT=your-telebirr-number
CHECK_ET_API_KEY=your-check-et-api-key
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_ROLE_KEY=...
GEMINI_API_KEY=...
REFERRAL_PAYOUT_ENCRYPTION_KEY=...
TELEGRAM_WEBHOOK_URL=https://your-project.vercel.app/api/telegram/webhook
TELEGRAM_WEBHOOK_SECRET=...
CRON_SECRET=...
CRON_JOB_ORG_API_KEY=...
TELEGRAM_WEBAPP_URL=https://your-project.vercel.app/admin # local/non-Vercel HTTPS fallback; Vercel derives /admin and /user
DEMO_MODE=false
ENABLE_LOCAL_ADMIN_SERVER=false
DEFAULT_TIMEZONE=Africa/Addis_Ababa
```

Set `SYSTEM_COIN_TOPUP_ETB_PER_COIN` to the real wallet conversion rate; `1` means 1 ETB per system coin. Fixed project charges use this same rate. Add the Check.et API key from its business dashboard as `CHECK_ET_API_KEY` in Vercel and local `.env` to enable automatic top-up verification. Set `SYSTEM_COIN_TOPUP_RECEIVER_ACCOUNT` and `SYSTEM_COIN_TOPUP_TELEBIRR_RECEIVER_ACCOUNT` to the actual destinations; the bot shows the selected provider's account to the payer. The required receiver name is fixed as `Abedurazak Umer Imam`; Check.et results that do not match it go to admin review. On Vercel, `/admin` and `/user` Mini App links use `VERCEL_PROJECT_PRODUCTION_URL`; the configured `TELEGRAM_WEBAPP_URL` supplies the HTTPS host outside Vercel. After deploying, send `/admin` and `/start` again to refresh their Telegram buttons.

Users open the role-aware Mini App from the main bot dashboard; the Referral withdrawal menu also links there when referral actions are enabled. It shows their projects and progress, wallet, referral balances, and payout history; active project staff see their assignments, and administrators are directed to the separate Admin Mini App. CBE is the only withdrawal method. Users register the account holder name and account number, then set a 10–128 character withdrawal password. Account details are encrypted with `REFERRAL_PAYOUT_ENCRYPTION_KEY`; the password is stored as a salted scrypt hash and five incorrect checks lock withdrawals for 30 minutes. Each request reserves earned referral commission and appears in the admin withdrawal review queue. An administrator reviews the request and performs the CBE transfer manually, then records the payment reference in the bot.

Use the exact Supabase project's URL and its service-role key. Keep service-role, Telegram, AI, webhook, and cron secrets in Vercel/Supabase secret storage only. Add the bot as an administrator of the private project storage channel so it can store uploads and retrieve them on request. Set optional membership variables as needed. The included `vercel.json` places the Python function in `lhr1` and allows up to 60 seconds for each request.

Generate the payout encryption key locally with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, then store it in Vercel and local `.env`. Keep this key stable: rotating it without re-encrypting saved payout details makes existing details unreadable.

After deployment, set the Telegram webhook using the same token, URL, and webhook secret:

```powershell
Copy-Item .env.example .env
# Fill the local .env with the matching Telegram values, then:
python -m app.webhook_admin set
```

The command prints webhook status, not the bot token. The webhook URL must be the deployed Vercel URL. Do not run polling mode for the same bot token while this webhook is active. In the bot's private chat, `/admin` opens the Mini App. The Vercel handler serves it at `/admin` and keeps `/login` as an alias for older Telegram Web App URLs.

## Local development

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Fill in the bot, Supabase, and AI credentials.
python -m app.main
```

Local polling starts the publishing and CRM workers directly. Stop it before setting the Telegram webhook. For a local webhook/Mini App URL, use a public HTTPS development tunnel and set `TELEGRAM_WEBAPP_URL` and `TELEGRAM_WEBHOOK_URL` accordingly.

## QA and regression tests

Run the local mocked/contract suite with `py -3 -m pytest -v`. Focused groups are available with `py -3 -m pytest -m security`, `py -3 -m pytest -m provider_mock`, `py -3 -m pytest -m payment_mock`, `py -3 -m pytest -m worker`, `py -3 -m pytest -m system_mock`, `py -3 -m pytest -m unit`, and `py -3 -m pytest -m migration_contract`.

The `live_supabase` test is excluded by default and accepts only `TEST_SUPABASE_URL` plus `TEST_SUPABASE_SERVICE_ROLE_KEY` when `RUN_SUPABASE_INTEGRATION=1`; these must point to a dedicated disposable test project. It never reads the normal `.env` file. There is no staging Telegram bot/channel or isolated live payment provider configured for automated end-to-end tests, so those integrations are not exercised by the local suite.

## Free-tier limits

This is best-effort hosting, not guaranteed 24/7 service. Vercel Hobby is restricted to personal, noncommercial use, so it is unsuitable for a public bot that accepts payments and pays referral earnings. Supabase Free has database, network, and project-activity limits. Telegram may also rate-limit messages. Monitor provider dashboards. Vercel terms: [Vercel Hobby plan](https://vercel.com/docs/plans/hobby). Supabase scheduling: [Supabase Cron](https://supabase.com/docs/guides/cron) and [`pg_net`](https://supabase.com/docs/guides/database/extensions/pg_net).

## Configuration and project notes

Copy [.env.example](.env.example) for local settings. `TELEGRAM_REQUIRED_CHANNELS` accepts semicolon-separated `chat_id|invite_url|title` entries. When empty, `TELEGRAM_CHANNEL_ID` is the fallback required channel. The bot must be an administrator in each required channel for Telegram membership checks.

Set `TELEGRAM_PROJECT_STORAGE_CHANNEL_ID` to a private Telegram channel that only the administrators and bot can access. The bot must be able to post, copy, and delete messages there; both project files and payment receipt images are stored there, then copied into an administrator chat only when requested for review.

Apply SQL migrations manually; the application never runs migrations on startup. Migration 011 uses Supabase Vault values named `vercel_app_url` and `vercel_cron_secret`. Do not store secrets in source control, migration files, or public database settings.

The bot can generate marketing drafts, but Telegram channel posting is only done after explicit approval. CRM messages respect stored preferences, claim leases, and retry/reconciliation rules. The default slash menu and `/help` are student-facing; admin-only command shortcuts are scoped to administrator chats. To use Gemini for post drafting, revisions, Amharic versions, content calendars, and CRM recommendations, set `GEMINI_API_KEY` in Vercel and select Gemini in Admin → AI Provider Settings. These features share the active provider/model selection and validate structured output with one repair attempt. Keep model identifiers current in the Supabase catalog; a configured key does not guarantee access to every model.
