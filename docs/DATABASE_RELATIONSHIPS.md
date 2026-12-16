# Database Relationships

The numbered SQL migrations are the schema source of truth. This inventory scans `migrations/*.sql`; it does not connect to or alter a live Supabase project. Apply migrations in numeric order. Column additions, RLS grants, and RPC bodies may be introduced in later migrations than a table's first creation.

**Tables discovered:** 48. **SQL functions discovered:** 97.

## Tables and declared foreign keys

- `academic_project_coin_commission_jobs` — created in `027_referral_history_leaderboard_and_quoted_coin_payment.sql`; → `academic_projects(id)`.
- `academic_project_events` — created in `007_academic_projects.sql`; → `academic_projects(id)`.
- `academic_project_expiry_notifications` — created in `024_project_draft_notices_and_user_deletion.sql`; no inline FK found in its create statement.
- `academic_project_files` — created in `007_academic_projects.sql`; → `academic_projects(id)`.
- `academic_project_ratings` — created in `023_customer_service_commissions_and_project_ratings.sql`; → `academic_projects(id)`.
- `academic_project_staff` — created in `013_staff_offers_and_fixed_coin_projects.sql`; no inline FK found in its create statement.
- `academic_project_staff_offers` — created in `013_staff_offers_and_fixed_coin_projects.sql`; → `academic_project_staff(telegram_user_id)`, → `academic_projects(id)`.
- `academic_projects` — created in `007_academic_projects.sql`; → `crm_customers(id)`.
- `admin_audit_logs` — created in `001_phase1_marketing.sql`; no inline FK found in its create statement.
- `ai_model_catalog` — created in `001_phase1_marketing.sql`; no inline FK found in its create statement.
- `ai_provider_settings` — created in `001_phase1_marketing.sql`; no inline FK found in its create statement.
- `ai_usage_logs` — created in `001_phase1_marketing.sql`; → `content_posts(id)`.
- `coin_discount_sessions` — created in `021_coin_discount_promotions.sql`; → `content_posts(id)`.
- `content_calendar` — created in `001_phase1_marketing.sql`; → `marketing_strategies(id)`.
- `content_posts` — created in `001_phase1_marketing.sql`; → `content_calendar(id)`.
- `content_publications` — created in `001_phase1_marketing.sql`; → `content_posts(id)`, → `scheduled_jobs(id)`.
- `content_revisions` — created in `001_phase1_marketing.sql`; → `content_posts(id)`.
- `crm_academic_outcomes` — created in `003_phase3_crm.sql`; → `crm_customers(id)`, → `crm_followup_jobs(id)`, → `crm_orders(id)`.
- `crm_admin_audit_logs` — created in `003_phase3_crm.sql`; no inline FK found in its create statement.
- `crm_contact_preferences` — created in `003_phase3_crm.sql`; → `crm_customers(id)`.
- `crm_customer_complaints` — created in `003_phase3_crm.sql`; → `crm_customers(id)`, → `crm_followup_jobs(id)`, → `crm_orders(id)`.
- `crm_customer_feedback` — created in `003_phase3_crm.sql`; → `crm_customers(id)`, → `crm_followup_jobs(id)`, → `crm_orders(id)`.
- `crm_customers` — created in `003_phase3_crm.sql`; → `content_posts(id)`, → `referral_campaigns(id)`.
- `crm_followup_controls` — created in `003_phase3_crm.sql`; no inline FK found in its create statement.
- `crm_followup_jobs` — created in `003_phase3_crm.sql`; → `crm_customers(id)`, → `crm_followup_settings(follow_up_type)`, → `crm_orders(id)`.
- `crm_followup_settings` — created in `003_phase3_crm.sql`; no inline FK found in its create statement.
- `crm_orders` — created in `003_phase3_crm.sql`; → `crm_customers(id)`.
- `marketing_events` — created in `001_phase1_marketing.sql`; → `content_posts(id)`.
- `marketing_strategies` — created in `001_phase1_marketing.sql`; no inline FK found in its create statement.
- `payment_receipt_image_claims` — created in `017_image_only_manual_coin_topups.sql`; no inline FK found in its create statement.
- `pending_telegram_starts` — created in `004_telegram_access.sql`; no inline FK found in its create statement.
- `referral_attributions` — created in `002_referral_campaigns.sql`; → `referral_campaigns(id)`, → `referral_participants(id)`, → `referral_participants(id, campaign_id)`.
- `referral_campaign_events` — created in `002_referral_campaigns.sql`; → `referral_campaigns(id)`, → `referral_participants(id)`.
- `referral_campaigns` — created in `002_referral_campaigns.sql`; no inline FK found in its create statement.
- `referral_participants` — created in `002_referral_campaigns.sql`; → `referral_campaigns(id)`.
- `referral_refund_events` — created in `002_referral_campaigns.sql`; → `referral_rewards(id)`.
- `referral_rewards` — created in `002_referral_campaigns.sql`; → `referral_attributions(id)`, → `referral_campaigns(id)`, → `referral_participants(id)`.
- `referral_risk_events` — created in `002_referral_campaigns.sql`; → `referral_campaigns(id)`, → `referral_participants(id)`, → `referral_rewards(id)`.
- `required_telegram_channels` — created in `004_telegram_access.sql`; no inline FK found in its create statement.
- `reward_ledger` — created in `002_referral_campaigns.sql`; → `referral_participants(id)`, → `referral_rewards(id)`, → `reward_ledger(id)`, → `withdrawal_requests(id)`.
- `scheduled_jobs` — created in `001_phase1_marketing.sql`; → `content_posts(id)`.
- `system_coin_ledger` — created in `005_system_coin_wallet.sql`; → `system_coin_topup_requests(id)`, → `system_coin_wallets(telegram_user_id)`.
- `system_coin_topup_referral_commission_jobs` — created in `025_async_coin_topup_referral_commissions.sql`; → `system_coin_topup_requests(id)`.
- `system_coin_topup_requests` — created in `005_system_coin_wallet.sql`; no inline FK found in its create statement.
- `system_coin_wallets` — created in `005_system_coin_wallet.sql`; no inline FK found in its create statement.
- `telegram_user_state` — created in `010_vercel_webhook_runtime.sql`; no inline FK found in its create statement.
- `telegram_webhook_updates` — created in `010_vercel_webhook_runtime.sql`; no inline FK found in its create statement.
- `withdrawal_requests` — created in `002_referral_campaigns.sql`; → `referral_participants(id)`.

## Database triggers

- `referral_withdrawal_commission_only` on `withdrawal_requests` → `require_commission_only_referral_withdrawal` (023_customer_service_commissions_and_project_ratings.sql)
- `reward_ledger_no_update` on `reward_ledger` → `referral_ledger_immutable` (002_referral_campaigns.sql)
- `system_coin_topup_referral_commission` on `system_coin_topup_requests` → `award_referral_commission_for_coin_topup` (023_customer_service_commissions_and_project_ratings.sql)

## SQL functions / RPC endpoints

- `academic_project_confirm_payment` — defined in `008_automatic_referral_commission.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `academic_project_intake_is_complete` — defined in `014_skippable_project_intake_and_progress_updates.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `academic_project_pay_quoted_coins` — defined in `027_referral_history_leaderboard_and_quoted_coin_payment.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `academic_project_submit` — defined in `007_academic_projects.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `academic_project_submit_fixed_coin_payment` — defined in `013_staff_offers_and_fixed_coin_projects.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `activate_coin_discount_session` — defined in `021_coin_discount_promotions.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `admin_take_academic_project` — defined in `013_staff_offers_and_fixed_coin_projects.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `approve_referral_reward` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `award_referral_commission_for_coin_topup` — defined in `023_customer_service_commissions_and_project_ratings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `begin_coin_discount_session` — defined in `021_coin_discount_promotions.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `cancel_scheduled_content` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `check_referral_promotion` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `claim_academic_project_expiry_notices` — defined in `024_project_draft_notices_and_user_deletion.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `claim_due_jobs` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `claim_due_telegram_webhook_updates` — defined in `010_vercel_webhook_runtime.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `claim_telegram_webhook_update` — defined in `010_vercel_webhook_runtime.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `complete_telegram_webhook_update` — defined in `010_vercel_webhook_runtime.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `consume_pending_telegram_start` — defined in `004_telegram_access.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `create_calendar_proposals` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `create_content_draft` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `create_referral_campaign` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_admin_set_exclusion` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_analytics` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_cancel_followup` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_capture_customer` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_claim_followups` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_create_order` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_feedback_action` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_finish_followup` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_get_language` — defined in `009_user_language_settings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_get_preferences` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_pause_followups` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_refresh_customer` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_refresh_inactive_customers` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_search_customers` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_set_academic_feedback` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_set_bot_blocked` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_set_language` — defined in `009_user_language_settings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_set_preference` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_update_complaint` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_update_followup_setting` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_update_order_status` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `crm_validate_followup_action` — defined in `003_phase3_crm.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `decide_referral_withdrawal` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `decide_system_coin_topup` — defined in `005_system_coin_wallet.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `delete_academic_project_draft` — defined in `024_project_draft_notices_and_user_deletion.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `end_coin_discount_session` — defined in `021_coin_discount_promotions.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `ensure_referral_service_commission_campaign` — defined in `008_automatic_referral_commission.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `expire_academic_project_drafts` — defined in `015_expire_academic_project_drafts.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `fail_coin_discount_session` — defined in `021_coin_discount_promotions.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `fail_telegram_webhook_update` — defined in `010_vercel_webhook_runtime.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `finish_publication_attempt` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `invoke_vercel_scheduled_runtime` — defined in `011_supabase_cron_vercel_worker.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `mark_academic_project_expiry_notice_sent` — defined in `024_project_draft_notices_and_user_deletion.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `mark_telegram_scheduled_content` — defined in `020_telegram_native_scheduling.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `marketing_analytics_report` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `offer_academic_project_to_staff` — defined in `013_staff_offers_and_fixed_coin_projects.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `pending_telegram_membership_checks` — defined in `010_vercel_webhook_runtime.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `process_academic_project_coin_commission_jobs` — defined in `027_referral_history_leaderboard_and_quoted_coin_payment.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `process_referral_campaign_lifecycle` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `process_system_coin_topup_referral_commission_jobs` — defined in `025_async_coin_topup_referral_commissions.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `process_verified_referral_payment` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `reconcile_expired_publish_jobs` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `record_check_et_system_coin_topup_verification` — defined in `022_check_et_coin_topup_verification.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `record_referral_start` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `record_system_coin_topup_verification` — defined in `006_verified_coin_topups.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `recover_failed_publication` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_analytics_report` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_campaign_report` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_commission_withdrawal_dashboard` — defined in `023_customer_service_commissions_and_project_ratings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_ledger_immutable` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_participant_dashboard` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `referral_top_referrers` — defined in `027_referral_history_leaderboard_and_quoted_coin_payment.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `register_referral_participant` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `request_referral_withdrawal` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `request_system_coin_topup` — defined in `005_system_coin_wallet.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `require_commission_only_referral_withdrawal` — defined in `023_customer_service_commissions_and_project_ratings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `resolve_publication_reconciliation` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `resolve_referral_campaign_for_content` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `resolve_referral_risk_event` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `resolve_telegram_native_schedule` — defined in `020_telegram_native_scheduling.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `respond_academic_project_offer` — defined in `013_staff_offers_and_fixed_coin_projects.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `reverse_referral_payment_reward` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `review_academic_project_payment_receipt` — defined in `018_manual_project_payment_receipts.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `save_content_revision` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `save_pending_telegram_start` — defined in `004_telegram_access.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `schedule_content_post` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `schedule_telegram_content_post` — defined in `020_telegram_native_scheduling.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `set_active_ai_provider` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `set_referral_campaign_status` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `start_publication_attempt` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `submit_academic_project_payment_receipt` — defined in `018_manual_project_payment_receipts.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `submit_academic_project_rating` — defined in `023_customer_service_commissions_and_project_ratings.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `submit_system_coin_topup_receipt` — defined in `006_verified_coin_topups.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `telegram_update_user_id` — defined in `028_serialize_telegram_user_updates.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `transition_content_post` — defined in `001_phase1_marketing.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).
- `update_referral_campaign_draft` — defined in `002_referral_campaigns.sql`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).

## Data-flow notes

- Application reads and writes use the Supabase service-role client. Telegram Mini App authorization and Telegram user/admin authorization are enforced in the application before sensitive RPCs are called; service-role RLS bypass makes those checks especially important.
- Financial operations that must be atomic are implemented as PostgreSQL functions: wallet top-ups, referral attribution/rewards/withdrawals, quoted project coin payments, and publication/CRM job claims.
- Durable queues have claim/lease or retry state in Supabase. See the migrations and workflow map for the table→worker edges.
