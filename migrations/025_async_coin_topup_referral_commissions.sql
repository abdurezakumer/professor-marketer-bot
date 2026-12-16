-- Keep wallet approval/Check.et credit independent from referral reward processing.
-- A commission failure must never roll back verified customer coins.

create table if not exists public.system_coin_topup_referral_commission_jobs (
    topup_request_id uuid primary key
        references public.system_coin_topup_requests(id) on delete restrict,
    status text not null default 'PENDING' check (status in ('PENDING', 'DONE')),
    attempt_count integer not null default 0 check (attempt_count >= 0),
    next_attempt_at timestamptz not null default now(),
    last_attempt_at timestamptz,
    processed_at timestamptz,
    last_error text,
    commission_result jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists system_coin_topup_referral_jobs_due_idx
    on public.system_coin_topup_referral_commission_jobs(next_attempt_at, created_at)
    where status = 'PENDING';

alter table public.system_coin_topup_referral_commission_jobs enable row level security;
drop policy if exists service_role_all on public.system_coin_topup_referral_commission_jobs;
create policy service_role_all on public.system_coin_topup_referral_commission_jobs
    for all to service_role using (true) with check (true);
revoke all on public.system_coin_topup_referral_commission_jobs from public, anon, authenticated;
grant select, insert, update, delete on public.system_coin_topup_referral_commission_jobs to service_role;

create or replace function public.award_referral_commission_for_coin_topup()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if new.status = 'APPROVED' and old.status is distinct from new.status then
        insert into public.system_coin_topup_referral_commission_jobs(topup_request_id)
        values (new.id)
        on conflict (topup_request_id) do nothing;
    end if;
    return new;
end;
$$;

create or replace function public.process_system_coin_topup_referral_commission_jobs(
    p_limit integer default 20
) returns table(
    topup_request_id uuid,
    outcome text,
    commission_result jsonb
)
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    job_row public.system_coin_topup_referral_commission_jobs%rowtype;
    request_row public.system_coin_topup_requests%rowtype;
    paid_etb numeric(18,2);
    verified_at_value timestamptz;
    attempt_number integer;
    result_value jsonb;
begin
    for job_row in
        select j.*
          from public.system_coin_topup_referral_commission_jobs j
         where j.status = 'PENDING'
           and j.next_attempt_at <= now()
         order by j.created_at
         limit least(greatest(coalesce(p_limit, 20), 1), 100)
         for update skip locked
    loop
        begin
            select * into request_row
              from public.system_coin_topup_requests
             where id = job_row.topup_request_id;

            if not found or request_row.status <> 'APPROVED' then
                result_value := jsonb_build_object('outcome', 'TOPUP_NOT_APPROVED');
            else
                paid_etb := coalesce(request_row.payment_amount_etb, request_row.payment_expected_amount_etb);
                verified_at_value := coalesce(request_row.payment_verified_at, request_row.decided_at, now());
                if paid_etb is null or paid_etb <= 0 then
                    result_value := jsonb_build_object('outcome', 'NO_CONFIRMED_AMOUNT');
                else
                    result_value := public.process_verified_referral_payment(
                        jsonb_build_object(
                            'payment_id', 'system-coin-topup:' || request_row.id::text,
                            'order_id', 'coin-topup:' || request_row.id::text,
                            'customer_telegram_user_id', request_row.telegram_user_id,
                            'amount_received', paid_etb,
                            'currency', 'ETB',
                            'payment_status', 'VERIFIED',
                            'refund_status', 'NOT_REFUNDED',
                            'verified_at', verified_at_value,
                            'service_key', 'SYSTEM_COIN_TOPUP',
                            'is_first_time_customer', false
                        ),
                        100,
                        true
                    );
                end if;
            end if;

            update public.system_coin_topup_referral_commission_jobs
               set status = 'DONE',
                   attempt_count = attempt_count + 1,
                   last_attempt_at = now(),
                   processed_at = now(),
                   last_error = null,
                   commission_result = result_value,
                   updated_at = now()
             where system_coin_topup_referral_commission_jobs.topup_request_id = job_row.topup_request_id;

            topup_request_id := job_row.topup_request_id;
            outcome := coalesce(result_value->>'outcome', 'DONE');
            commission_result := result_value;
            return next;
        exception when others then
            attempt_number := job_row.attempt_count + 1;
            update public.system_coin_topup_referral_commission_jobs
               set attempt_count = attempt_number,
                   last_attempt_at = now(),
                   next_attempt_at = now() + make_interval(mins => least(60, attempt_number * 2)),
                   last_error = left(sqlstate || ': ' || sqlerrm, 500),
                   commission_result = jsonb_build_object('outcome', 'RETRY'),
                   updated_at = now()
             where system_coin_topup_referral_commission_jobs.topup_request_id = job_row.topup_request_id;

            topup_request_id := job_row.topup_request_id;
            outcome := 'RETRY';
            commission_result := jsonb_build_object('outcome', 'RETRY');
            return next;
        end;
    end loop;
end;
$$;

revoke all on function public.award_referral_commission_for_coin_topup() from public, anon, authenticated;
revoke all on function public.process_system_coin_topup_referral_commission_jobs(integer) from public, anon, authenticated;
grant execute on function public.process_system_coin_topup_referral_commission_jobs(integer) to service_role;
