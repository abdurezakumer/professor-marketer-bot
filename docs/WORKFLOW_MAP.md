# Workflow Map

This document follows registered entry points through their services, Supabase transactions/queues, and user or administrator response. Detailed function-level edges are in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).

## Application startup and request paths

```mermaid
flowchart TD
    START[app.main.main / Vercel api handler] --> CFG[Load Settings and validate required values]
    CFG --> BUILD[build_application: construct services and register handlers]
    BUILD --> MODE{Runtime mode}
    MODE -->|Polling| INIT[post_init: bot identity, commands, long-running workers]
    MODE -->|Webhook| AUTH[Verify Telegram secret]
    AUTH --> CLAIM[Claim update_id and per-user lease in Supabase]
    CLAIM --> UPDATE[Process one ordered update for this Telegram user]
    UPDATE --> PERSIST[Persist conversation state and complete claim]
    UPDATE -->|uncaught exception| FAIL[Log traceback, safe user reference, throttled admin alert]
    FAIL --> RETRY[Mark queued update failed for retry / return webhook failure]
    INIT --> SHUTDOWN[post_shutdown: stop workers and web server]
```

## User registration, membership, and dashboard

1. Telegram `/start` enters `start_command`; the handler extracts a referral or content-post start parameter.
2. `required_channel_gate` checks configured channels with Telegram membership methods. If a user is not a member, the bot shows join links and a recheck button; unresolved checks can be persisted for the scheduled membership worker.
3. `_complete_start` captures the CRM customer, stores a valid referral attribution when present, records a bot-start event, and renders the user dashboard.
4. Dashboard callbacks route to wallet, projects, referrals, language/preferences, help, and support. `load_user_language` is registered before user-facing handlers.
5. CRM capture and referral attribution are separate durable operations; the `/start` handler logs failures and still provides the basic dashboard.

## Wallet top-up

1. `wallet_callback` displays configured package amounts and provider choices. `wallet_text_input` captures the optional promo code and receipt type; media/text handlers normalize images, PDFs, URLs, references, and SMS evidence.
2. `SystemCoinWalletService.create_topup_request` validates amount, promo snapshot, receipt fingerprint, age constraints, and stores evidence through the configured private Telegram channel.
3. If Check.et is configured and evidence supports verification, the service calls Check.et and validates completion, receiver name/account, amount due, currency, freshness, and duplicate claims.
4. A fully matched payment is credited by a database transaction that updates the wallet and inserts the unique system-coin ledger record. Referral commission is queued separately so a reward-processing error cannot roll back the wallet credit.
5. Unmatched, stale, duplicate, or inconclusive evidence remains pending. Admins open stored evidence, approve/reject through `wallet_admin_callback`, and the database records the decision and any wallet credit atomically.
6. Customer and administrator notifications follow the saved outcome. Error handlers use safe messages; operator details remain in application logs/admin controls.

## Referral attribution, commission, and payout

1. Referral dashboard creates/loads an automatic service commission participant and displays referral links.
2. A referred user starts the bot with the referral parameter; `record_referral_start` applies first-valid attribution and records referral events/risk flags.
3. Verified top-ups and eligible project payments call `process_verified_referral_payment` with a stable payment ID. The processor rejects duplicates and ineligible payments, applies campaign limits, records reward status, ledger entries, and events.
4. Top-up commission processing uses `system_coin_topup_referral_commission_jobs`; quoted-project wallet payment uses `academic_project_coin_commission_jobs`. Workers claim due work and retry SQL failures with backoff.
5. Referral history resolves referred Telegram IDs to CRM display names/usernames. Reward history maps reward-ledger rows through their reward IDs. The leaderboard reports the top five ETB commission earners, net of reversals, with successful distinct referred customers.
6. A participant requests withdrawal; payout details are encrypted, the request reserves only available Birr commission, and admins review and mark the manual payout. No referral commission is converted into system coins.

## Academic project

```mermaid
stateDiagram-v2
    [*] --> DRAFT: user selects project type
    DRAFT --> SUBMITTED: complete intake / attach files
    DRAFT --> PAID: fixed-price proposal or research paper paid in coins
    SUBMITTED --> UNDER_REVIEW: admin review
    UNDER_REVIEW --> QUOTED: admin sets ETB quotation
    QUOTED --> PAID: user accepts and wallet RPC debits sufficient coins
    QUOTED --> AWAITING_PAYMENT: accepted with insufficient wallet balance
    AWAITING_PAYMENT --> PAID: coin payment or approved stored image receipt
    PAID --> ASSIGNED: admin assigns, admin takes, or first staff offer acceptance
    ASSIGNED --> IN_PROGRESS: staff/admin starts and reports progress
    IN_PROGRESS --> QUALITY_CONTROL: work submitted for QC
    QUALITY_CONTROL --> READY_FOR_DELIVERY: admin passes QC
    READY_FOR_DELIVERY --> DELIVERED: files sent to customer
    DELIVERED --> COMPLETED: customer confirms/rates
```

1. `start_project_types` opens a project-specific intake. `project_callback` edits dashboards; free text and uploads are routed by `project_text_input` and `project_file_input` and stored in Supabase with Telegram storage-channel references.
2. Fixed-price proposal/research paper submission invokes `academic_project_submit_fixed_coin_payment`. Other project types submit for admin review.
3. Admin sets a quotation. On acceptance, `academic_project_pay_quoted_coins` locks the project and wallet, checks the quote and receipt state, debits coins, writes the unique project ledger entry, transitions to PAID, and queues commission in one transaction. If funds are insufficient, it records the accepted quote as AWAITING_PAYMENT with no debit; the user can top up, retry coin payment, or submit an image receipt.
4. Manual receipts are stored in the private project channel and reviewed by administrators. The approval RPC confirms project payment and records referral commission.
5. Admins offer a PAID project to multiple active staff. The database awards the project to the first staff member who accepts and marks competing offers taken. Admins may also assign/take the project directly.
6. Staff/admin progress updates persist as project events and send a detailed progress bar to the customer. QC precedes delivery. Delivery completion triggers rating controls and staff rating storage.
7. Abandoned drafts are reminded and expired by the scheduled worker; users can delete their own drafts.

## Marketing post lifecycle

1. Admin opens the marketing manager and selects a provider/model, category, language, and topic. `ContentGenerator` loads strategy/model settings, validates configuration, constructs prompts, generates structured output, checks claims and campaign terms, reviews quality, optionally generates/archives an image, stores AI usage, and saves a pending draft.
2. Draft edits/revisions and Amharic variants return to the same content pipeline. Approval transitions are authorized and recorded before publication.
3. Admin chooses publish-now, database schedule, or optional Telegram-native schedule. Approved posts use the publishing worker's atomic job claim and lease; channel permissions and campaign state are checked before send.
4. Confirmed sends record Telegram message IDs and publication state. Network ambiguity or partial split sends enter reconciliation rather than automatic duplicate publication. Admin resolves using channel inspection.
5. Supabase Cron or local polling invokes the worker; `cron-job.org` can call the protected worker endpoint when configured.

## CRM and follow-up

1. `/start` or project intake captures customer identity and acquisition metadata. Admin CRM commands and the Mini App search/detail actions read customer/order/feedback/follow-up data.
2. CRM order workflow records operational status, not proof of payment. Separate verified payment flows remain the payment source of truth.
3. SQL triggers/functions schedule follow-up jobs after configured workflow events. `CRMFollowupWorker` claims due jobs, observes message preferences, sends localized messages with callback keyboards, then records sent/skipped/failed/reconciliation state.
4. User callbacks save feedback, delivery confirmation, complaint, academic outcome, and opt-out preferences through validated RPCs. Admins can pause/cancel jobs, manage complaints/settings, and review analytics.

## Admin Mini App action

1. Browser loads `/admin` and Telegram injects signed `initData`.
2. Browser sends it with an allowlisted action/params to `/api/admin/dashboard` or `/api/admin/action`.
3. `validate_init_data` checks Telegram HMAC and freshness and enforces the admin allowlist. `_dispatch_action` validates parameters and calls the same domain services used by Telegram admin callbacks.
4. Results are JSON-serialized; expected validation errors return 400, invalid auth returns 401, and unexpected failures return a generic 503 while server logs record error type.

## Notifications and failure paths

- User-facing notifications are sent after database outcomes, not before a money/state transition is durable.
- Referral commission notifications follow processed commission job results.
- Publishing, CRM, referral, webhook, membership, and draft-notice jobs persist enough state for retry or reconciliation.
- Telegram API failures are caught in workers; webhook and Mini App boundaries return generic errors and log internal context. The global update error handler is the final safety net for uncaught Telegram handler exceptions.
