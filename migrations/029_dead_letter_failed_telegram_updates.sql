-- Stop a permanently failing update from blocking every later update from the
-- same user. Keep exhausted payloads for diagnosis and explicit operator retry.

alter table public.telegram_webhook_updates
    add column if not exists dead_lettered_at timestamptz;

alter table public.telegram_webhook_updates
    drop constraint if exists telegram_webhook_updates_status_check;

alter table public.telegram_webhook_updates
    add constraint telegram_webhook_updates_status_check
        check (status in ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'DEAD'));

create index if not exists telegram_webhook_updates_dead_lettered_idx
    on public.telegram_webhook_updates (dead_lettered_at desc)
    where status = 'DEAD';

create or replace function public.fail_telegram_webhook_update(
    p_update_id bigint,
    p_error_code text
)
returns void
language sql
security definer
set search_path = public, pg_temp
as $$
    update public.telegram_webhook_updates
       set status = case when attempt_count >= 8 then 'DEAD' else 'FAILED' end,
           dead_lettered_at = case when attempt_count >= 8 then now() else null end,
           lease_expires_at = null,
           last_error_code = left(coalesce(p_error_code, 'unknown'), 100)
     where update_id = p_update_id
       and status = 'PROCESSING';
$$;

revoke all on function public.fail_telegram_webhook_update(bigint, text) from public, anon, authenticated;
grant execute on function public.fail_telegram_webhook_update(bigint, text) to service_role;
