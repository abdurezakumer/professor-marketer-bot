-- Serialize webhook work for each Telegram user so concurrent Vercel requests
-- cannot overwrite the same multi-step conversation state.

alter table public.telegram_webhook_updates
    add column if not exists telegram_user_id bigint
        check (telegram_user_id is null or telegram_user_id > 0);

create or replace function public.telegram_update_user_id(p_payload jsonb)
returns bigint
language sql
immutable
set search_path = public, pg_temp
as $$
    with candidates(value) as (
        values
            (p_payload #>> '{message,from,id}'),
            (p_payload #>> '{edited_message,from,id}'),
            (p_payload #>> '{channel_post,from,id}'),
            (p_payload #>> '{edited_channel_post,from,id}'),
            (p_payload #>> '{callback_query,from,id}'),
            (p_payload #>> '{inline_query,from,id}'),
            (p_payload #>> '{chosen_inline_result,from,id}'),
            (p_payload #>> '{shipping_query,from,id}'),
            (p_payload #>> '{pre_checkout_query,from,id}'),
            (p_payload #>> '{poll_answer,user,id}'),
            (p_payload #>> '{my_chat_member,from,id}'),
            (p_payload #>> '{chat_member,from,id}'),
            (p_payload #>> '{chat_join_request,from,id}')
    ), first_candidate as (
        select value
          from candidates
         where value ~ '^[1-9][0-9]{0,18}$'
         limit 1
    )
    select case
        when value::numeric <= 9223372036854775807 then value::bigint
        else null
    end
      from first_candidate;
$$;

revoke all on function public.telegram_update_user_id(jsonb) from public, anon, authenticated;
grant execute on function public.telegram_update_user_id(jsonb) to service_role;

update public.telegram_webhook_updates
   set telegram_user_id = public.telegram_update_user_id(payload)
 where telegram_user_id is null
   and payload <> '{}'::jsonb;

-- Do not rewrite live leases during deployment. If multiple webhook requests
-- for one user are still running, drain/stop webhook intake and apply again.
do $$
begin
    if exists (
        select 1
          from public.telegram_webhook_updates
         where status = 'PROCESSING'
           and telegram_user_id is not null
           and lease_expires_at > now()
         group by telegram_user_id
        having count(*) > 1
    ) then
        raise exception 'Multiple live Telegram update leases exist for one user; pause webhook intake, let requests finish, then retry migration 028.';
    end if;
end;
$$;

with ranked_processing as (
    select update_id,
           row_number() over (
               partition by telegram_user_id
               order by lease_expires_at desc nulls last, received_at, update_id
           ) as lease_rank
      from public.telegram_webhook_updates
     where status = 'PROCESSING'
       and telegram_user_id is not null
)
update public.telegram_webhook_updates as updates
   set status = 'FAILED',
       lease_expires_at = null,
       last_error_code = 'recovered_duplicate_user_lease'
  from ranked_processing
 where updates.update_id = ranked_processing.update_id
   and ranked_processing.lease_rank > 1;

create index if not exists telegram_webhook_updates_user_due_idx
    on public.telegram_webhook_updates (telegram_user_id, status, update_id)
    where telegram_user_id is not null;

create unique index if not exists telegram_webhook_one_processing_update_per_user_idx
    on public.telegram_webhook_updates (telegram_user_id)
    where telegram_user_id is not null and status = 'PROCESSING';

create or replace function public.claim_telegram_webhook_update(
    p_update_id bigint,
    p_payload jsonb,
    p_lease_seconds integer default 360
)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    user_id bigint := public.telegram_update_user_id(p_payload);
begin
    insert into public.telegram_webhook_updates (update_id, payload, telegram_user_id, status)
    values (p_update_id, p_payload, user_id, 'PENDING')
    on conflict (update_id) do update
        set telegram_user_id = coalesce(
            public.telegram_webhook_updates.telegram_user_id,
            excluded.telegram_user_id
        );

    if user_id is not null then
        update public.telegram_webhook_updates as stale
           set status = 'FAILED',
               lease_expires_at = null,
               last_error_code = 'recovered_expired_user_lease'
         where stale.telegram_user_id = user_id
           and stale.update_id <> p_update_id
           and stale.status = 'PROCESSING'
           and stale.lease_expires_at < now();
    end if;

    begin
        update public.telegram_webhook_updates as current_update
           set status = 'PROCESSING',
               attempt_count = current_update.attempt_count + 1,
               lease_expires_at = now() + make_interval(secs => greatest(30, least(p_lease_seconds, 3600))),
               last_error_code = null
         where current_update.update_id = p_update_id
           and (
               current_update.status in ('PENDING', 'FAILED')
               or (current_update.status = 'PROCESSING' and current_update.lease_expires_at < now())
           )
           and (
               current_update.telegram_user_id is null
               or not exists (
                   select 1
                     from public.telegram_webhook_updates as active_update
                    where active_update.telegram_user_id = current_update.telegram_user_id
                      and active_update.update_id <> current_update.update_id
                      and active_update.status = 'PROCESSING'
                      and active_update.lease_expires_at > now()
               )
           )
           and (
               current_update.telegram_user_id is null
               or not exists (
                   select 1
                     from public.telegram_webhook_updates as earlier_update
                    where earlier_update.telegram_user_id = current_update.telegram_user_id
                      and earlier_update.update_id < current_update.update_id
                      and earlier_update.status in ('PENDING', 'FAILED', 'PROCESSING')
               )
           );
        return found;
    exception when unique_violation then
        -- Another invocation won the per-user lease. Leave this update queued.
        return false;
    end;
end;
$$;

create or replace function public.claim_due_telegram_webhook_updates(
    p_limit integer default 5,
    p_lease_seconds integer default 360
)
returns table(update_id bigint, payload jsonb)
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    update public.telegram_webhook_updates as stale
       set status = 'FAILED',
           lease_expires_at = null,
           last_error_code = 'recovered_expired_user_lease'
     where stale.status = 'PROCESSING'
       and stale.lease_expires_at < now();

    begin
        return query
        with candidates as (
            select updates.update_id
              from public.telegram_webhook_updates as updates
             where updates.status in ('PENDING', 'FAILED')
               and (
                   updates.telegram_user_id is null
                   or not exists (
                       select 1
                         from public.telegram_webhook_updates as active_update
                        where active_update.telegram_user_id = updates.telegram_user_id
                          and active_update.status = 'PROCESSING'
                   )
               )
               and (
                   updates.telegram_user_id is null
                   or not exists (
                       select 1
                         from public.telegram_webhook_updates as earlier_update
                        where earlier_update.telegram_user_id = updates.telegram_user_id
                          and earlier_update.update_id < updates.update_id
                          and earlier_update.status in ('PENDING', 'FAILED', 'PROCESSING')
                   )
               )
             order by updates.received_at, updates.update_id
             for update of updates skip locked
             limit greatest(1, least(p_limit, 25))
        ), claimed as (
            update public.telegram_webhook_updates as updates
               set status = 'PROCESSING',
                   attempt_count = updates.attempt_count + 1,
                   lease_expires_at = now() + make_interval(secs => greatest(30, least(p_lease_seconds, 3600))),
                   last_error_code = null
              from candidates
             where updates.update_id = candidates.update_id
            returning updates.update_id, updates.payload
        )
        select claimed.update_id, claimed.payload from claimed;
    exception when unique_violation then
        -- A direct webhook claim won the user lease after candidate selection.
        return;
    end;
end;
$$;

-- The receipt fingerprint registry is backend-only; add RLS as a second guard.
alter table public.payment_receipt_image_claims enable row level security;
revoke all on table public.payment_receipt_image_claims from public, anon, authenticated;
grant all on table public.payment_receipt_image_claims to service_role;
drop policy if exists service_role_all on public.payment_receipt_image_claims;
create policy service_role_all on public.payment_receipt_image_claims
    for all to service_role using (true) with check (true);

revoke all on function public.claim_telegram_webhook_update(bigint, jsonb, integer) from public, anon, authenticated;
grant execute on function public.claim_telegram_webhook_update(bigint, jsonb, integer) to service_role;
revoke all on function public.claim_due_telegram_webhook_updates(integer, integer) from public, anon, authenticated;
grant execute on function public.claim_due_telegram_webhook_updates(integer, integer) to service_role;
