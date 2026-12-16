-- Release referral commissions when a referred customer's coin top-up is approved,
-- restrict Birr withdrawals to the automatic commission campaign, and record
-- customer delivery ratings against the project staff member.

create or replace function public.award_referral_commission_for_coin_topup()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    paid_etb numeric(18,2);
    verified_at_value timestamptz;
begin
    if new.status <> 'APPROVED' or old.status = 'APPROVED' then
        return new;
    end if;

    paid_etb := coalesce(new.payment_amount_etb, new.payment_expected_amount_etb);
    if paid_etb is null or paid_etb <= 0 then
        return new;
    end if;
    verified_at_value := coalesce(new.payment_verified_at, new.decided_at, now());

    perform public.process_verified_referral_payment(
        jsonb_build_object(
            'payment_id', 'system-coin-topup:' || new.id::text,
            'order_id', 'coin-topup:' || new.id::text,
            'customer_telegram_user_id', new.telegram_user_id,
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
    return new;
end;
$$;

drop trigger if exists system_coin_topup_referral_commission on public.system_coin_topup_requests;
create trigger system_coin_topup_referral_commission
after update of status on public.system_coin_topup_requests
for each row
when (new.status = 'APPROVED' and old.status is distinct from new.status)
execute function public.award_referral_commission_for_coin_topup();

create or replace function public.require_commission_only_referral_withdrawal()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare campaign_key text;
begin
    select c.system_campaign_key
      into campaign_key
      from public.referral_participants p
      join public.referral_campaigns c on c.id = p.campaign_id
     where p.id = new.participant_id;

    if campaign_key is distinct from 'service_commission_1y' or new.currency <> 'ETB' then
        raise exception 'withdrawals_are_limited_to_earned_birr_commission';
    end if;
    return new;
end;
$$;

drop trigger if exists referral_withdrawal_commission_only on public.withdrawal_requests;
create trigger referral_withdrawal_commission_only
before insert on public.withdrawal_requests
for each row
execute function public.require_commission_only_referral_withdrawal();

update public.referral_campaigns
   set description = 'Earn Birr commission from each referred customer’s verified coin top-ups and eligible service payments for one year after their referral.',
       objective = 'Reward referral marketers when referred customers complete verified coin top-ups or service payments.',
       landing_message = 'Share your unique referral link. Verified coin top-ups and eligible service payments by your referred customer can earn you Birr commission for one year.',
       terms = 'The first valid referral link used for a Telegram account is retained. Earn the campaign percentage of verified, non-refunded coin top-ups and eligible service payments in ETB during the 365 days after attribution. Top-up commission is based on the confirmed amount paid. Only approved or trusted-verified payments qualify. Rewards may be reviewed for suspicious activity and are reversed for refunds. Birr withdrawals are limited to earned commission and are subject to the stated minimum. Referral links must be shared lawfully and without spam, misleading claims, self-referrals, or fake accounts. Earnings are not guaranteed.',
       updated_at = now()
 where system_campaign_key = 'service_commission_1y';

create or replace function public.referral_commission_withdrawal_dashboard(p_telegram_user_id bigint)
returns table(
    participant_id uuid,
    campaign_name text,
    currency char(3),
    available_balance numeric,
    minimum_withdrawal_amount numeric
)
language sql
security definer
set search_path = public, pg_temp
as $$
    select p.id, c.name, c.currency,
           coalesce((
               select sum(l.amount)
                 from public.reward_ledger l
                where l.participant_id = p.id
                  and l.currency = 'ETB'
                  and l.balance_bucket = 'AVAILABLE'
           ), 0),
           c.minimum_withdrawal_amount
      from public.referral_participants p
      join public.referral_campaigns c on c.id = p.campaign_id
     where p.telegram_user_id = p_telegram_user_id
       and p.status = 'ACTIVE'
       and c.system_campaign_key = 'service_commission_1y'
       and c.currency = 'ETB'
     order by p.created_at desc
$$;

revoke all on function public.referral_commission_withdrawal_dashboard(bigint) from public, anon, authenticated;
grant execute on function public.referral_commission_withdrawal_dashboard(bigint) to service_role;

alter table public.academic_projects
    drop constraint if exists academic_projects_service_type_check,
    add constraint academic_projects_service_type_check
        check (service_type in (
            'ASSIGNMENT', 'RESEARCH_PROPOSAL', 'RESEARCH_PAPER', 'LAB_REPORT',
            'LITERATURE_REVIEW', 'THESIS_DISSERTATION', 'CASE_STUDY', 'PROJECT_REPORT',
            'WEB_DEVELOPMENT', 'MAP_CREATION', 'OTHER'
        ));

create table if not exists public.academic_project_ratings (
    project_id uuid primary key references public.academic_projects(id) on delete restrict,
    customer_telegram_user_id bigint not null check (customer_telegram_user_id > 0),
    staff_telegram_user_id bigint check (staff_telegram_user_id is null or staff_telegram_user_id > 0),
    rating smallint not null check (rating between 1 and 5),
    created_at timestamptz not null default now()
);

create index if not exists academic_project_ratings_staff_idx
    on public.academic_project_ratings(staff_telegram_user_id, created_at desc)
    where staff_telegram_user_id is not null;

create or replace view public.academic_project_staff_rating_summary as
select staff_telegram_user_id,
       count(*)::integer as rating_count,
       round(avg(rating)::numeric, 2) as average_rating
  from public.academic_project_ratings
 where staff_telegram_user_id is not null
 group by staff_telegram_user_id;

revoke all on public.academic_project_staff_rating_summary from public, anon, authenticated;
grant select on public.academic_project_staff_rating_summary to service_role;

alter table public.academic_project_ratings enable row level security;
drop policy if exists service_role_all on public.academic_project_ratings;
create policy service_role_all on public.academic_project_ratings
    for all to service_role using (true) with check (true);
revoke all on public.academic_project_ratings from public, anon, authenticated;
grant select, insert, update, delete on public.academic_project_ratings to service_role;

create or replace function public.submit_academic_project_rating(
    p_project uuid,
    p_telegram_user_id bigint,
    p_rating smallint
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    project_row public.academic_projects;
    rating_row public.academic_project_ratings;
    outcome text;
begin
    if p_telegram_user_id is null or p_telegram_user_id <= 0 or p_rating is null or p_rating not between 1 and 5 then
        raise exception 'invalid_academic_project_rating';
    end if;

    select * into project_row
      from public.academic_projects
     where id = p_project and telegram_user_id = p_telegram_user_id
       and status in ('DELIVERED', 'COMPLETED')
     for share;
    if not found then
        raise exception 'academic_project_not_available_for_rating';
    end if;

    insert into public.academic_project_ratings(
        project_id, customer_telegram_user_id, staff_telegram_user_id, rating
    ) values (
        project_row.id, p_telegram_user_id, project_row.assigned_staff_telegram_user_id, p_rating
    ) on conflict (project_id) do nothing
    returning * into rating_row;

    if found then
        outcome := 'RATING_SAVED';
        insert into public.academic_project_events(project_id, actor_telegram_user_id, event_type, details)
        values(project_row.id, p_telegram_user_id, 'CUSTOMER_RATED_DELIVERY', jsonb_build_object(
            'rating', rating_row.rating,
            'staff_telegram_user_id', rating_row.staff_telegram_user_id
        ));
    else
        outcome := 'ALREADY_RATED';
        select * into rating_row
          from public.academic_project_ratings
         where project_id = project_row.id;
    end if;

    return jsonb_build_object(
        'outcome', outcome,
        'project_id', rating_row.project_id,
        'rating', rating_row.rating,
        'staff_telegram_user_id', rating_row.staff_telegram_user_id
    );
end;
$$;

revoke all on function public.award_referral_commission_for_coin_topup() from public, anon, authenticated;
revoke all on function public.require_commission_only_referral_withdrawal() from public, anon, authenticated;
revoke all on function public.submit_academic_project_rating(uuid, bigint, smallint) from public, anon, authenticated;
grant execute on function public.submit_academic_project_rating(uuid, bigint, smallint) to service_role;
