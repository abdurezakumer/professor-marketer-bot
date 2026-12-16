-- Show referral customers in histories, expose an aggregate leaderboard, and
-- atomically charge quoted academic projects from the system coin wallet.

create or replace function public.referral_top_referrers(p_limit integer default 5)
returns table(
    display_name text,
    telegram_username text,
    successful_referrals bigint,
    earnings numeric
)
language sql
security definer
set search_path = public, pg_temp
as $$
    with earned as (
        select rp.telegram_user_id,
               count(distinct rr.referred_telegram_user_id)::bigint as successful_referrals,
               sum(greatest(rr.reward_amount - rr.reversed_amount, 0))::numeric as earnings
          from public.referral_rewards rr
          join public.referral_participants rp on rp.id = rr.participant_id
          join public.referral_campaigns rc on rc.id = rr.campaign_id
         where rc.system_campaign_key = 'service_commission_1y'
           and rr.currency = 'ETB'
           and rr.status in ('APPROVED', 'AVAILABLE', 'RESERVED_FOR_WITHDRAWAL', 'PAID')
         group by rp.telegram_user_id
        having sum(greatest(rr.reward_amount - rr.reversed_amount, 0)) > 0
    )
    select case
               when nullif(trim(cc.display_name), '') is null or trim(cc.display_name) = 'Telegram customer'
                 then coalesce('@' || nullif(trim(both '@' from coalesce(cc.telegram_username, '')), ''), 'Telegram user')
               else trim(cc.display_name)
           end,
           nullif(trim(both '@' from coalesce(cc.telegram_username, '')), ''),
           earned.successful_referrals,
           earned.earnings
      from earned
      left join public.crm_customers cc on cc.telegram_user_id = earned.telegram_user_id
     order by earned.earnings desc, earned.successful_referrals desc,
              lower(coalesce(cc.display_name, '')) asc
     limit least(greatest(coalesce(p_limit, 5), 1), 5)
$$;

revoke all on function public.referral_top_referrers(integer) from public, anon, authenticated;
grant execute on function public.referral_top_referrers(integer) to service_role;

create table if not exists public.academic_project_coin_commission_jobs (
    academic_project_id uuid primary key
        references public.academic_projects(id) on delete restrict,
    max_reward_percentage numeric(7,4) not null check (max_reward_percentage > 0 and max_reward_percentage <= 100),
    risk_review_enabled boolean not null default true,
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

create index if not exists academic_project_coin_commission_jobs_due_idx
    on public.academic_project_coin_commission_jobs(next_attempt_at, created_at)
    where status = 'PENDING';

alter table public.academic_project_coin_commission_jobs enable row level security;
drop policy if exists service_role_all on public.academic_project_coin_commission_jobs;
create policy service_role_all on public.academic_project_coin_commission_jobs
    for all to service_role using (true) with check (true);
revoke all on public.academic_project_coin_commission_jobs from public, anon, authenticated;
grant select, insert, update, delete on public.academic_project_coin_commission_jobs to service_role;

create or replace function public.academic_project_pay_quoted_coins(
    p_project uuid,
    p_telegram_user_id bigint,
    p_etb_per_coin numeric,
    p_max_reward_percentage numeric,
    p_risk_review_enabled boolean
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    project_row public.academic_projects;
    coin_cost numeric(18,2);
    new_balance numeric(18,2);
    quote_accepted boolean;
begin
    if p_project is null or p_telegram_user_id is null or p_telegram_user_id <= 0 then
        raise exception 'invalid_project_payment_customer';
    end if;
    if p_etb_per_coin is null or p_etb_per_coin <= 0 then
        raise exception 'invalid_coin_rate';
    end if;

    select * into project_row
      from public.academic_projects ap
     where ap.id = p_project and ap.telegram_user_id = p_telegram_user_id
     for update;
    if not found then
        return jsonb_build_object('outcome', 'NOT_FOUND');
    end if;
    if project_row.status = 'PAID' then
        return jsonb_build_object('outcome', 'ALREADY_PAID', 'project', to_jsonb(project_row));
    end if;
    if project_row.status not in ('QUOTED', 'AWAITING_PAYMENT') then
        return jsonb_build_object('outcome', 'INVALID_STATUS', 'project', to_jsonb(project_row));
    end if;
    if project_row.quoted_amount is null or project_row.quoted_amount <= 0
       or upper(coalesce(project_row.quote_currency, '')) <> 'ETB' then
        return jsonb_build_object('outcome', 'UNSUPPORTED_QUOTATION', 'project', to_jsonb(project_row));
    end if;
    if project_row.payment_receipt_status = 'PENDING' then
        return jsonb_build_object('outcome', 'RECEIPT_PENDING', 'project', to_jsonb(project_row));
    end if;

    quote_accepted := project_row.status = 'QUOTED';
    coin_cost := ceil((project_row.quoted_amount / p_etb_per_coin) * 100) / 100;
    insert into public.system_coin_wallets(telegram_user_id)
    values (p_telegram_user_id)
    on conflict (telegram_user_id) do nothing;
    select w.balance into new_balance
      from public.system_coin_wallets w
     where w.telegram_user_id = p_telegram_user_id
     for update;

    if new_balance < coin_cost then
        if quote_accepted then
            update public.academic_projects ap
               set status = 'AWAITING_PAYMENT', updated_at = now()
             where ap.id = project_row.id
             returning * into project_row;
            insert into public.academic_project_events(project_id, actor_telegram_user_id, event_type, details)
            values (project_row.id, p_telegram_user_id, 'QUOTE_ACCEPTED', jsonb_build_object(
                'quoted_amount', project_row.quoted_amount,
                'currency', project_row.quote_currency,
                'required_coins', coin_cost,
                'wallet_balance', new_balance
            ));
        end if;
        return jsonb_build_object(
            'outcome', 'INSUFFICIENT_BALANCE',
            'quote_accepted', quote_accepted,
            'project', to_jsonb(project_row),
            'balance', new_balance,
            'required_coins', coin_cost
        );
    end if;

    update public.system_coin_wallets w
       set balance = w.balance - coin_cost, updated_at = now()
     where w.telegram_user_id = p_telegram_user_id
     returning w.balance into new_balance;

    update public.academic_projects ap
       set status = 'PAID',
           paid_system_coins = coin_cost,
           submitted_at = coalesce(ap.submitted_at, now()),
           updated_at = now()
     where ap.id = project_row.id
     returning * into project_row;

    insert into public.system_coin_ledger(
        telegram_user_id, academic_project_id, amount, balance_after, entry_type, note, created_by
    ) values (
        p_telegram_user_id, project_row.id, -coin_cost, new_balance, 'SPEND',
        'Quoted academic project ' || project_row.project_code || ' · ' || project_row.quoted_amount::text || ' ETB',
        p_telegram_user_id
    );
    insert into public.academic_project_events(project_id, actor_telegram_user_id, event_type, details)
    values
        (project_row.id, p_telegram_user_id, case when quote_accepted then 'QUOTE_ACCEPTED_AND_PAID' else 'QUOTED_PROJECT_PAID_WITH_COINS' end,
            jsonb_build_object('quoted_amount', project_row.quoted_amount, 'currency', project_row.quote_currency)),
        (project_row.id, p_telegram_user_id, 'SYSTEM_COIN_PAYMENT', jsonb_build_object(
            'quoted_amount', project_row.quoted_amount,
            'system_coins_spent', coin_cost,
            'balance_after', new_balance
        ));

    insert into public.academic_project_coin_commission_jobs(
        academic_project_id, max_reward_percentage, risk_review_enabled
    ) values (
        project_row.id, p_max_reward_percentage, p_risk_review_enabled
    )
    on conflict (academic_project_id) do nothing;

    return jsonb_build_object(
        'outcome', 'PAID',
        'quote_accepted', quote_accepted,
        'project', to_jsonb(project_row),
        'balance', new_balance,
        'system_coins_spent', coin_cost
    );
end;
$$;

create or replace function public.process_academic_project_coin_commission_jobs(
    p_limit integer default 20
) returns table(
    academic_project_id uuid,
    outcome text,
    commission_result jsonb
)
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    job_row public.academic_project_coin_commission_jobs%rowtype;
    project_row public.academic_projects%rowtype;
    result_value jsonb;
    attempt_number integer;
begin
    for job_row in
        select j.*
          from public.academic_project_coin_commission_jobs j
         where j.status = 'PENDING' and j.next_attempt_at <= now()
         order by j.created_at
         limit least(greatest(coalesce(p_limit, 20), 1), 100)
         for update skip locked
    loop
        begin
            select * into project_row
              from public.academic_projects ap
             where ap.id = job_row.academic_project_id;
            if not found or project_row.status <> 'PAID' or project_row.paid_system_coins is null then
                result_value := jsonb_build_object('outcome', 'PROJECT_NOT_PAID_WITH_COINS');
            else
                result_value := public.process_verified_referral_payment(
                    jsonb_build_object(
                        'payment_id', 'academic-project:' || project_row.id::text || ':quoted-coin-payment-v1',
                        'order_id', project_row.project_code || '-quoted-coin-payment',
                        'customer_id', project_row.customer_id::text,
                        'customer_telegram_user_id', project_row.telegram_user_id,
                        'amount_received', project_row.quoted_amount,
                        'currency', upper(project_row.quote_currency),
                        'payment_status', 'VERIFIED',
                        'refund_status', 'NOT_REFUNDED',
                        'verified_at', coalesce(project_row.updated_at, now()),
                        'service_key', project_row.service_type,
                        'is_first_time_customer', false
                    ),
                    job_row.max_reward_percentage,
                    job_row.risk_review_enabled
                );
            end if;

            update public.academic_project_coin_commission_jobs j
               set status = 'DONE',
                   attempt_count = j.attempt_count + 1,
                   last_attempt_at = now(),
                   processed_at = now(),
                   last_error = null,
                   commission_result = result_value,
                   updated_at = now()
             where j.academic_project_id = job_row.academic_project_id;

            academic_project_id := job_row.academic_project_id;
            outcome := coalesce(result_value->>'outcome', 'DONE');
            commission_result := result_value;
            return next;
        exception when others then
            attempt_number := job_row.attempt_count + 1;
            update public.academic_project_coin_commission_jobs j
               set attempt_count = attempt_number,
                   last_attempt_at = now(),
                   next_attempt_at = now() + make_interval(mins => least(60, attempt_number * 2)),
                   last_error = left(sqlstate || ': ' || sqlerrm, 500),
                   commission_result = jsonb_build_object('outcome', 'RETRY'),
                   updated_at = now()
             where j.academic_project_id = job_row.academic_project_id;
            academic_project_id := job_row.academic_project_id;
            outcome := 'RETRY';
            commission_result := jsonb_build_object('outcome', 'RETRY');
            return next;
        end;
    end loop;
end;
$$;

revoke all on function public.academic_project_pay_quoted_coins(uuid,bigint,numeric,numeric,boolean) from public, anon, authenticated;
revoke all on function public.process_academic_project_coin_commission_jobs(integer) from public, anon, authenticated;
grant execute on function public.academic_project_pay_quoted_coins(uuid,bigint,numeric,numeric,boolean) to service_role;
grant execute on function public.process_academic_project_coin_commission_jobs(integer) to service_role;
