-- The referral processor declared a local variable named `status` and also
-- queried referral_rewards.status without a table alias. PostgreSQL rejected
-- those statements as ambiguous, causing queued coin-top-up commissions to retry.

create or replace function public.process_verified_referral_payment(
    p_payment jsonb,
    p_max_reward_percentage numeric,
    p_risk_review_enabled boolean
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    a public.referral_attributions%rowtype;
    c public.referral_campaigns%rowtype;
    r public.referral_rewards%rowtype;
    participant public.referral_participants%rowtype;
    payment_id text;
    order_id text;
    amount numeric;
    reward numeric;
    cap_remaining numeric;
    budget_remaining numeric;
    verified_at timestamptz;
    reward_status text;
    risk text := 'CLEAR';
    is_reserved boolean := false;
begin
    if p_payment->>'payment_status' <> 'VERIFIED'
       or coalesce(p_payment->>'refund_status', 'NOT_REFUNDED') <> 'NOT_REFUNDED' then
        raise exception 'payment_not_eligible';
    end if;

    payment_id := p_payment->>'payment_id';
    order_id := p_payment->>'order_id';
    amount := (p_payment->>'amount_received')::numeric;
    verified_at := (p_payment->>'verified_at')::timestamptz;
    if payment_id is null or order_id is null or amount <= 0 or verified_at is null then
        raise exception 'invalid_verified_payment';
    end if;

    select * into r
      from public.referral_rewards rr
     where rr.qualifying_payment_id = payment_id;
    if found then
        return jsonb_build_object('outcome', 'DUPLICATE_EVENT', 'reward_id', r.id,
            'reward_amount', r.reward_amount, 'currency', r.currency);
    end if;

    select * into a
      from public.referral_attributions ra
     where ra.referred_telegram_user_id = (p_payment->>'customer_telegram_user_id')::bigint;
    if not found then
        return jsonb_build_object('outcome', 'NO_ATTRIBUTION');
    end if;

    select * into participant
      from public.referral_participants rp
     where rp.id = a.participant_id
     for update;
    select * into c
      from public.referral_campaigns rc
     where rc.id = a.campaign_id
     for update;

    select * into r
      from public.referral_rewards rr
     where rr.qualifying_payment_id = payment_id;
    if found then
        return jsonb_build_object('outcome', 'DUPLICATE_EVENT', 'reward_id', r.id,
            'reward_amount', r.reward_amount, 'currency', r.currency);
    end if;
    if exists (
        select 1 from public.referral_rewards rr
         where rr.campaign_id = c.id and rr.qualifying_order_id = order_id
    ) then
        return jsonb_build_object('outcome', 'ORDER_ALREADY_REWARDED');
    end if;
    if c.reward_type = 'FIXED' and exists (
        select 1 from public.referral_rewards rr
         where rr.campaign_id = c.id
           and rr.referred_telegram_user_id = a.referred_telegram_user_id
           and rr.status not in ('REJECTED', 'REVERSED', 'EXPIRED')
    ) then
        return jsonb_build_object('outcome', 'CUSTOMER_ALREADY_REWARDED');
    end if;
    if c.status <> 'ACTIVE' then
        return jsonb_build_object('outcome', 'CAMPAIGN_NOT_ACTIVE');
    end if;
    if verified_at < c.campaign_start_at or verified_at >= c.campaign_end_at then
        return jsonb_build_object('outcome', 'OUTSIDE_CAMPAIGN_PERIOD');
    end if;
    if verified_at > a.attributed_at + make_interval(days => c.attribution_window_days) then
        update public.referral_attributions
           set attribution_status = 'EXPIRED', updated_at = now()
         where id = a.id;
        return jsonb_build_object('outcome', 'ATTRIBUTION_EXPIRED');
    end if;
    if c.new_customer_only and coalesce((p_payment->>'is_first_time_customer')::boolean, false) is not true then
        update public.referral_attributions
           set attribution_status = 'DISQUALIFIED', qualification_status = 'REJECTED', updated_at = now()
         where id = a.id;
        insert into public.referral_campaign_events(
            campaign_id, event_type, participant_id, referred_telegram_user_id, related_order_id, related_payment_id
        ) values (
            c.id, 'EXISTING_CUSTOMER_DISQUALIFIED', participant.id,
            a.referred_telegram_user_id, order_id, payment_id
        );
        return jsonb_build_object('outcome', 'EXISTING_CUSTOMER_DISQUALIFIED');
    end if;
    if upper(p_payment->>'currency') <> c.currency then
        return jsonb_build_object('outcome', 'CURRENCY_MISMATCH');
    end if;
    if amount < c.minimum_qualifying_amount then
        return jsonb_build_object('outcome', 'BELOW_MINIMUM');
    end if;
    if cardinality(c.eligible_services) > 0
       and not ((p_payment->>'service_key') = any(c.eligible_services)) then
        return jsonb_build_object('outcome', 'SERVICE_NOT_ELIGIBLE');
    end if;

    if c.reward_type = 'FIXED' then
        reward := c.reward_amount;
    else
        if c.reward_percentage > p_max_reward_percentage then
            raise exception 'reward_percentage_exceeds_system_maximum';
        end if;
        reward := round(amount * c.reward_percentage / 100, c.currency_minor_units);
    end if;
    if c.maximum_reward_per_order is not null then
        reward := least(reward, c.maximum_reward_per_order);
    end if;
    if c.maximum_reward_per_customer is not null then
        select c.maximum_reward_per_customer - coalesce(sum(rr.reward_amount - rr.reversed_amount), 0)
          into cap_remaining
          from public.referral_rewards rr
         where rr.campaign_id = c.id
           and rr.referred_telegram_user_id = a.referred_telegram_user_id
           and rr.status not in ('REJECTED', 'REVERSED', 'EXPIRED');
        reward := least(reward, greatest(0, cap_remaining));
    end if;
    if c.maximum_reward_per_referrer is not null then
        select c.maximum_reward_per_referrer - coalesce(sum(rr.reward_amount - rr.reversed_amount), 0)
          into cap_remaining
          from public.referral_rewards rr
         where rr.campaign_id = c.id
           and rr.participant_id = participant.id
           and rr.status not in ('REJECTED', 'REVERSED', 'EXPIRED');
        reward := least(reward, greatest(0, cap_remaining));
    end if;
    reward := round(reward, c.currency_minor_units);
    if reward <= 0 then
        return jsonb_build_object('outcome', 'REWARD_CAP_REACHED');
    end if;

    if c.budget_limit is not null then
        budget_remaining := c.budget_limit - c.budget_reserved - c.budget_spent;
        if budget_remaining < reward then
            update public.referral_campaigns
               set status = 'EXHAUSTED', updated_at = now()
             where id = c.id;
            insert into public.referral_campaign_events(
                campaign_id, event_type, participant_id, referred_telegram_user_id, related_order_id, related_payment_id
            ) values (
                c.id, 'CAMPAIGN_EXHAUSTED', participant.id,
                a.referred_telegram_user_id, order_id, payment_id
            );
            return jsonb_build_object('outcome', 'BUDGET_EXHAUSTED');
        end if;
    end if;

    select count(*) into cap_remaining
      from public.referral_attributions ra
     where ra.participant_id = participant.id
       and ra.attributed_at >= now() - interval '24 hours';
    if cap_remaining > 10 and p_risk_review_enabled then
        risk := 'REVIEW';
    end if;
    if risk = 'REVIEW' then
        reward_status := 'PENDING_VALIDATION';
    elsif c.reward_requires_manual_approval then
        reward_status := 'PENDING_APPROVAL';
    else
        reward_status := 'AVAILABLE';
    end if;
    is_reserved := reward_status = 'AVAILABLE' or c.budget_reserves_pending;

    insert into public.referral_rewards(
        campaign_id, participant_id, attribution_id, referred_telegram_user_id,
        qualifying_order_id, qualifying_payment_id, customer_was_first_time, reward_type,
        reward_amount, currency, qualifying_amount, calculation_basis, campaign_snapshot,
        budget_reserved, status, risk_status
    ) values (
        c.id, participant.id, a.id, a.referred_telegram_user_id,
        order_id, payment_id, coalesce((p_payment->>'is_first_time_customer')::boolean, false),
        c.reward_type, reward, c.currency, amount,
        case when c.reward_type = 'FIXED' then 'fixed_per_qualifying_order' else 'percentage_of_verified_payment' end,
        jsonb_build_object(
            'configuration_version', c.configuration_version, 'reward_type', c.reward_type,
            'reward_amount', c.reward_amount, 'reward_percentage', c.reward_percentage,
            'minimum_qualifying_amount', c.minimum_qualifying_amount,
            'maximum_reward_per_order', c.maximum_reward_per_order,
            'maximum_reward_per_customer', c.maximum_reward_per_customer,
            'maximum_reward_per_referrer', c.maximum_reward_per_referrer,
            'currency', c.currency, 'currency_minor_units', c.currency_minor_units,
            'campaign_start_at', c.campaign_start_at, 'campaign_end_at', c.campaign_end_at,
            'attribution_window_days', c.attribution_window_days,
            'eligible_services', c.eligible_services, 'new_customer_only', c.new_customer_only,
            'terms', c.terms,
            'calculation_basis', 'verified amount received from the trusted payment source; later refunds are processed separately'
        ),
        is_reserved, reward_status, risk
    ) returning * into r;

    if is_reserved then
        update public.referral_campaigns
           set budget_reserved = budget_reserved + reward, updated_at = now()
         where id = c.id;
    end if;
    if reward_status = 'AVAILABLE' then
        insert into public.reward_ledger(
            transaction_group_id, participant_id, reward_id, transaction_type,
            balance_bucket, amount, currency, transaction_reference, reason
        ) values (
            gen_random_uuid(), participant.id, r.id, 'REWARD_EARNED', 'AVAILABLE',
            reward, c.currency, payment_id, 'Verified qualifying referral payment'
        );
    end if;

    update public.referral_attributions
       set attribution_status = case when reward_status = 'PENDING_VALIDATION' then 'ATTRIBUTED' else 'QUALIFIED' end,
           qualification_status = case when reward_status = 'PENDING_VALIDATION' then 'PENDING_VALIDATION' else 'QUALIFIED' end,
           qualified_order_id = order_id,
           qualified_payment_id = payment_id,
           qualified_at = verified_at,
           risk_status = risk,
           updated_at = now()
     where id = a.id;

    insert into public.referral_campaign_events(
        campaign_id, event_type, participant_id, referred_telegram_user_id,
        related_order_id, related_payment_id, metadata
    ) values (
        c.id, 'QUALIFYING_PAYMENT_RECORDED', participant.id, a.referred_telegram_user_id,
        order_id, payment_id,
        jsonb_build_object('reward_id', r.id, 'reward_amount', reward, 'currency', c.currency,
            'status', reward_status)
    );
    if risk = 'REVIEW' then
        insert into public.referral_risk_events(
            campaign_id, participant_id, referred_telegram_user_id, reward_id, risk_type, severity, details
        ) values (
            c.id, participant.id, a.referred_telegram_user_id, r.id,
            'HIGH_REFERRAL_VELOCITY', 'MEDIUM', jsonb_build_object('attributed_referrals_24h', cap_remaining)
        );
    end if;

    return jsonb_build_object(
        'outcome', reward_status, 'reward_id', r.id, 'participant_id', participant.id,
        'referrer_telegram_user_id', participant.telegram_user_id,
        'reward_amount', reward, 'currency', c.currency, 'risk_status', risk
    );
end;
$$;

-- Retry existing commission jobs immediately with the corrected function.
update public.system_coin_topup_referral_commission_jobs
   set next_attempt_at = now(), updated_at = now()
 where status = 'PENDING';

-- Drain the repaired queue now; the operation is idempotent and the worker
-- continues processing any later top-ups or transient failures.
select * from public.process_system_coin_topup_referral_commission_jobs(100);
