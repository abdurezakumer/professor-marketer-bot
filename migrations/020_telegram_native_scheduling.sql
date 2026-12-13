-- Mark schedules stored in Telegram's server-side queue so the database worker
-- never sends the same post a second time.

alter table public.scheduled_jobs
    add column if not exists scheduler_backend text not null default 'WORKER'
        check (scheduler_backend in ('WORKER', 'TELEGRAM'));

alter table public.scheduled_jobs
    add column if not exists telegram_scheduled_message_ids bigint[] not null default '{}';

create index if not exists scheduled_jobs_backend_due_idx
    on public.scheduled_jobs(scheduler_backend, status, scheduled_at);

create or replace function public.schedule_telegram_content_post(
    p_content_post_id uuid, p_scheduled_at timestamptz, p_admin bigint,
    p_destination_chat_id text
) returns public.scheduled_jobs
language plpgsql security definer set search_path = public as $$
declare post_row content_posts; result scheduled_jobs;
begin
    if nullif(trim(p_destination_chat_id), '') is null then raise exception 'channel_not_configured'; end if;
    if p_scheduled_at <= now() then raise exception 'schedule_must_be_in_future'; end if;
    select * into post_row from content_posts where id = p_content_post_id for update;
    if not found then raise exception 'content_not_found'; end if;
    if post_row.status not in ('APPROVED', 'SCHEDULED') then raise exception 'content_not_approved'; end if;
    if post_row.status = 'SCHEDULED' then
        update scheduled_jobs set status = 'CANCELLED', updated_at = now()
          where related_record_id = post_row.id and status in ('PENDING', 'RETRY_WAIT');
    end if;
    update content_posts set status = 'SCHEDULED', scheduled_at = p_scheduled_at,
        telegram_chat_id = p_destination_chat_id, updated_at = now()
      where id = post_row.id;
    insert into scheduled_jobs (related_record_id, scheduled_at, destination_chat_id, max_attempts, scheduler_backend)
      values (post_row.id, p_scheduled_at, p_destination_chat_id, 1, 'TELEGRAM') returning * into result;
    insert into admin_audit_logs (admin_telegram_id, action, entity_type, entity_id, previous_state, new_state)
    values (p_admin, 'content_scheduled_telegram_native', 'content_post', post_row.id::text,
      jsonb_build_object('status', post_row.status, 'scheduled_at', post_row.scheduled_at),
      jsonb_build_object('status', 'SCHEDULED', 'scheduled_at', p_scheduled_at,
        'job_id', result.id, 'scheduler_backend', 'TELEGRAM'));
    return result;
end $$;

create or replace function public.mark_telegram_scheduled_content(
    p_content_post_id uuid, p_message_ids bigint[], p_admin bigint
) returns public.scheduled_jobs
language plpgsql security definer set search_path = public as $$
declare post_row content_posts; job_row scheduled_jobs;
begin
    if coalesce(cardinality(p_message_ids), 0) < 1 then
        raise exception 'telegram_schedule_missing_message_ids';
    end if;

    select * into post_row from content_posts where id = p_content_post_id for update;
    if not found or post_row.status <> 'SCHEDULED' or post_row.scheduled_at <= now() then
        raise exception 'content_not_scheduled_for_future';
    end if;

    select * into job_row from scheduled_jobs
      where related_record_id = p_content_post_id and scheduler_backend = 'TELEGRAM'
        and status in ('PENDING', 'RETRY_WAIT')
      order by created_at desc limit 1 for update;
    if not found then raise exception 'scheduled_job_not_found'; end if;

    update scheduled_jobs set scheduler_backend = 'TELEGRAM',
        telegram_scheduled_message_ids = p_message_ids,
        next_retry_at = null, locked_at = null, locked_by = null, updated_at = now()
      where id = job_row.id returning * into job_row;

    insert into admin_audit_logs (admin_telegram_id, action, entity_type, entity_id, previous_state, new_state)
    values (p_admin, 'telegram_native_schedule_created', 'content_post', p_content_post_id::text,
      jsonb_build_object('job_id', job_row.id, 'backend', 'WORKER'),
      jsonb_build_object('job_id', job_row.id, 'backend', 'TELEGRAM', 'scheduled_message_ids', p_message_ids));
    return job_row;
end $$;

create or replace function public.resolve_telegram_native_schedule(
    p_content_post_id uuid, p_outcome text, p_admin bigint
) returns public.content_posts
language plpgsql security definer set search_path = public as $$
declare post_row content_posts; job_row scheduled_jobs; result content_posts;
begin
    if p_outcome not in ('CONFIRMED_PUBLISHED', 'CONFIRMED_NOT_PUBLISHED') then
        raise exception 'invalid_telegram_schedule_outcome';
    end if;
    select * into post_row from content_posts where id = p_content_post_id for update;
    if not found or post_row.status <> 'SCHEDULED' or post_row.scheduled_at > now() then
        raise exception 'telegram_schedule_not_due';
    end if;
    select * into job_row from scheduled_jobs
      where related_record_id = p_content_post_id and scheduler_backend = 'TELEGRAM'
        and status in ('PENDING', 'RETRY_WAIT')
      order by created_at desc limit 1 for update;
    if not found then raise exception 'telegram_schedule_not_active'; end if;

    if p_outcome = 'CONFIRMED_PUBLISHED' then
        update scheduled_jobs set status = 'COMPLETED', completed_at = now(), updated_at = now()
          where id = job_row.id;
        insert into content_publications (content_post_id, scheduled_job_id, destination_chat_id,
            attempt_number, publication_status, error_message, completed_at)
        values (post_row.id, job_row.id, job_row.destination_chat_id, 1, 'SUCCEEDED',
            'Administrator confirmed the Telegram-native post was visible in the channel.', now());
        update content_posts set status = 'PUBLISHED', published_at = coalesce(post_row.scheduled_at, now()), updated_at = now()
          where id = post_row.id returning * into result;
    else
        update scheduled_jobs set status = 'CANCELLED', updated_at = now() where id = job_row.id;
        update content_posts set status = 'APPROVED', scheduled_at = null, updated_at = now()
          where id = post_row.id returning * into result;
    end if;

    insert into admin_audit_logs (admin_telegram_id, action, entity_type, entity_id, previous_state, new_state)
    values (p_admin, 'telegram_native_schedule_resolved', 'content_post', post_row.id::text,
      jsonb_build_object('status', post_row.status, 'outcome', p_outcome),
      jsonb_build_object('status', result.status, 'job_id', job_row.id));
    return result;
end $$;

create or replace function public.claim_due_jobs(p_worker text, p_limit integer default 10)
returns setof public.scheduled_jobs language sql security definer set search_path = public as $$
    with due as (
        select j.id from scheduled_jobs j
        join content_posts p on p.id = j.related_record_id
        where j.job_type = 'PUBLISH_CONTENT'
          and j.scheduler_backend = 'WORKER'
          and j.status in ('PENDING', 'RETRY_WAIT')
          and j.scheduled_at <= now()
          and (j.next_retry_at is null or j.next_retry_at <= now())
          and j.attempt_count < j.max_attempts
          and p.status = 'SCHEDULED'
          and p.scheduled_at <= now()
        order by j.scheduled_at, j.created_at
        for update of j skip locked
        limit greatest(1, least(p_limit, 100))
    )
    update scheduled_jobs j set status = 'PROCESSING', locked_at = now(), locked_by = p_worker,
        attempt_count = attempt_count + 1, last_attempt_at = now(), updated_at = now()
    from due where j.id = due.id returning j.*;
$$;

revoke all on function public.schedule_telegram_content_post(uuid, timestamptz, bigint, text) from public, anon, authenticated;
grant execute on function public.schedule_telegram_content_post(uuid, timestamptz, bigint, text) to service_role;
revoke all on function public.mark_telegram_scheduled_content(uuid, bigint[], bigint) from public, anon, authenticated;
grant execute on function public.mark_telegram_scheduled_content(uuid, bigint[], bigint) to service_role;
revoke all on function public.resolve_telegram_native_schedule(uuid, text, bigint) from public, anon, authenticated;
grant execute on function public.resolve_telegram_native_schedule(uuid, text, bigint) to service_role;
revoke all on function public.claim_due_jobs(text, integer) from public, anon, authenticated;
grant execute on function public.claim_due_jobs(text, integer) to service_role;
