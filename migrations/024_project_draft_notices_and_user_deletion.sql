-- Warn users before the existing seven-day draft expiry, retain an outbox
-- notice after deletion, and let customers permanently delete their own drafts.

create table if not exists public.academic_project_expiry_notifications (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null,
    telegram_user_id bigint not null check (telegram_user_id > 0),
    project_code text not null,
    notice_type text not null check (notice_type in ('EXPIRING', 'EXPIRED')),
    activity_at timestamptz not null,
    created_at timestamptz not null default now(),
    claim_token uuid,
    claimed_until timestamptz,
    attempt_count integer not null default 0 check (attempt_count >= 0),
    sent_at timestamptz,
    unique (project_id, notice_type, activity_at)
);

create index if not exists academic_project_expiry_notifications_due_idx
    on public.academic_project_expiry_notifications(created_at)
    where sent_at is null;

alter table public.academic_project_expiry_notifications enable row level security;
drop policy if exists service_role_all on public.academic_project_expiry_notifications;
create policy service_role_all on public.academic_project_expiry_notifications
    for all to service_role using (true) with check (true);
revoke all on public.academic_project_expiry_notifications from public, anon, authenticated;
grant select, insert, update, delete on public.academic_project_expiry_notifications to service_role;

create or replace function public.claim_academic_project_expiry_notices(
    p_claim_token uuid,
    p_limit integer default 20,
    p_lease_seconds integer default 300
) returns table(
    id uuid,
    telegram_user_id bigint,
    project_code text,
    notice_type text,
    created_at timestamptz
)
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if p_claim_token is null then
        raise exception 'expiry_notice_claim_token_required';
    end if;

    delete from public.academic_project_expiry_notifications n
     where n.notice_type = 'EXPIRING'
       and n.sent_at is null
       and not exists (
           select 1
             from public.academic_projects p
             cross join lateral (
                 select greatest(
                     coalesce(p.updated_at, p.created_at),
                     coalesce((select max(e.created_at) from public.academic_project_events e where e.project_id = p.id), p.created_at),
                     coalesce((select max(f.created_at) from public.academic_project_files f where f.project_id = p.id), p.created_at)
                 ) as last_activity
             ) activity
            where p.id = n.project_id
              and p.status = 'DRAFT'
              and activity.last_activity = n.activity_at
              and activity.last_activity <= now() - interval '6 days'
              and activity.last_activity > now() - interval '7 days'
       );

    return query
    with candidates as (
        select n.id
          from public.academic_project_expiry_notifications n
         where n.sent_at is null
           and (n.claimed_until is null or n.claimed_until < now())
         order by n.created_at, n.id
         limit least(greatest(coalesce(p_limit, 20), 1), 100)
         for update skip locked
    ), claimed as (
        update public.academic_project_expiry_notifications n
           set claim_token = p_claim_token,
               claimed_until = now() + make_interval(secs => least(greatest(coalesce(p_lease_seconds, 300), 30), 3600)),
               attempt_count = n.attempt_count + 1
          from candidates c
         where n.id = c.id
        returning n.id, n.telegram_user_id, n.project_code, n.notice_type, n.created_at
    )
    select claimed.id, claimed.telegram_user_id, claimed.project_code, claimed.notice_type, claimed.created_at
      from claimed;
end;
$$;

create or replace function public.mark_academic_project_expiry_notice_sent(
    p_notification uuid,
    p_claim_token uuid
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare marked boolean;
begin
    update public.academic_project_expiry_notifications
       set sent_at = now(), claimed_until = null
     where id = p_notification
       and claim_token = p_claim_token
       and sent_at is null;
    marked := found;
    return jsonb_build_object('sent', marked);
end;
$$;

create or replace function public.delete_academic_project_draft(
    p_project uuid,
    p_telegram_user_id bigint
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare project_row public.academic_projects;
begin
    select * into project_row
      from public.academic_projects
     where id = p_project
       and telegram_user_id = p_telegram_user_id
       and status = 'DRAFT'
     for update;
    if not found then
        return jsonb_build_object('outcome', 'NOT_DRAFT');
    end if;
    if exists (
        select 1 from public.system_coin_ledger
         where academic_project_id = project_row.id
    ) then
        return jsonb_build_object('outcome', 'HAS_LEDGER');
    end if;

    delete from public.academic_project_expiry_notifications
     where project_id = project_row.id
       and notice_type = 'EXPIRING'
       and sent_at is null;
    delete from public.academic_project_staff_offers where project_id = project_row.id;
    delete from public.academic_project_events where project_id = project_row.id;
    delete from public.academic_project_files where project_id = project_row.id;
    delete from public.academic_projects where id = project_row.id and status = 'DRAFT';

    return jsonb_build_object('outcome', 'DELETED', 'project_code', project_row.project_code);
end;
$$;

create or replace function public.expire_academic_project_drafts()
returns integer
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    warning_ids uuid[];
    expired_ids uuid[];
    deleted_count integer := 0;
begin
    select coalesce(array_agg(stale.id), '{}'::uuid[])
      into warning_ids
      from (
          select p.id
            from public.academic_projects p
           cross join lateral (
               select greatest(
                   coalesce(p.updated_at, p.created_at),
                   coalesce((select max(e.created_at) from public.academic_project_events e where e.project_id = p.id), p.created_at),
                   coalesce((select max(f.created_at) from public.academic_project_files f where f.project_id = p.id), p.created_at)
               ) as last_activity
           ) activity
           where p.status = 'DRAFT'
             and activity.last_activity <= now() - interval '6 days'
             and activity.last_activity > now() - interval '7 days'
             and not exists (
                 select 1 from public.academic_project_expiry_notifications n
                  where n.project_id = p.id and n.notice_type = 'EXPIRING'
                    and n.activity_at = activity.last_activity
             )
             and not exists (select 1 from public.system_coin_ledger l where l.academic_project_id = p.id)
           order by p.created_at
           limit 200
           for update of p skip locked
      ) stale;

    if cardinality(warning_ids) > 0 then
        insert into public.academic_project_expiry_notifications(
            project_id, telegram_user_id, project_code, notice_type, activity_at
        )
        select p.id, p.telegram_user_id, p.project_code, 'EXPIRING', activity.last_activity
          from public.academic_projects p
          cross join lateral (
              select greatest(
                  coalesce(p.updated_at, p.created_at),
                  coalesce((select max(e.created_at) from public.academic_project_events e where e.project_id = p.id), p.created_at),
                  coalesce((select max(f.created_at) from public.academic_project_files f where f.project_id = p.id), p.created_at)
              ) as last_activity
          ) activity
         where p.id = any(warning_ids)
        on conflict (project_id, notice_type, activity_at) do nothing;
    end if;

    select coalesce(array_agg(stale.id), '{}'::uuid[])
      into expired_ids
      from (
          select p.id
            from public.academic_projects p
           cross join lateral (
               select greatest(
                   coalesce(p.updated_at, p.created_at),
                   coalesce((select max(e.created_at) from public.academic_project_events e where e.project_id = p.id), p.created_at),
                   coalesce((select max(f.created_at) from public.academic_project_files f where f.project_id = p.id), p.created_at)
               ) as last_activity
           ) activity
           where p.status = 'DRAFT'
             and activity.last_activity < now() - interval '7 days'
             and not exists (select 1 from public.system_coin_ledger l where l.academic_project_id = p.id)
           order by p.created_at
           limit 200
           for update of p skip locked
      ) stale;

    if cardinality(expired_ids) = 0 then
        return 0;
    end if;

    delete from public.academic_project_expiry_notifications
     where project_id = any(expired_ids)
       and notice_type = 'EXPIRING'
       and sent_at is null;

    insert into public.academic_project_expiry_notifications(
        project_id, telegram_user_id, project_code, notice_type, activity_at
    )
    select p.id, p.telegram_user_id, p.project_code, 'EXPIRED', activity.last_activity
      from public.academic_projects p
      cross join lateral (
          select greatest(
              coalesce(p.updated_at, p.created_at),
              coalesce((select max(e.created_at) from public.academic_project_events e where e.project_id = p.id), p.created_at),
              coalesce((select max(f.created_at) from public.academic_project_files f where f.project_id = p.id), p.created_at)
          ) as last_activity
      ) activity
     where p.id = any(expired_ids)
    on conflict (project_id, notice_type, activity_at) do nothing;

    delete from public.academic_project_staff_offers where project_id = any(expired_ids);
    delete from public.academic_project_events where project_id = any(expired_ids);
    delete from public.academic_project_files where project_id = any(expired_ids);
    delete from public.academic_projects where id = any(expired_ids) and status = 'DRAFT';

    get diagnostics deleted_count = row_count;
    return deleted_count;
end;
$$;

revoke all on function public.claim_academic_project_expiry_notices(uuid, integer, integer) from public, anon, authenticated;
revoke all on function public.mark_academic_project_expiry_notice_sent(uuid, uuid) from public, anon, authenticated;
revoke all on function public.delete_academic_project_draft(uuid, bigint) from public, anon, authenticated;
revoke all on function public.expire_academic_project_drafts() from public, anon, authenticated;
grant execute on function public.claim_academic_project_expiry_notices(uuid, integer, integer) to service_role;
grant execute on function public.mark_academic_project_expiry_notice_sent(uuid, uuid) to service_role;
grant execute on function public.delete_academic_project_draft(uuid, bigint) to service_role;
grant execute on function public.expire_academic_project_drafts() to postgres;

