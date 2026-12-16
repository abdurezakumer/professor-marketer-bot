-- Save each referral user's CBE payout destination and lock withdrawals behind
-- an application-verified, scrypt-hashed password with database lockout state.

create table if not exists public.referral_payout_profiles (
    telegram_user_id bigint primary key check (telegram_user_id > 0),
    payout_method text not null default 'CBE' check (payout_method = 'CBE'),
    account_details_ciphertext text not null,
    account_details_masked text not null check (char_length(account_details_masked) <= 40),
    withdrawal_password_salt text,
    withdrawal_password_hash text,
    failed_password_attempts smallint not null default 0
        check (failed_password_attempts between 0 and 5),
    password_locked_until timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check ((withdrawal_password_salt is null) = (withdrawal_password_hash is null)),
    check (withdrawal_password_salt is null or withdrawal_password_salt ~ '^[0-9a-f]{32}$'),
    check (withdrawal_password_hash is null or withdrawal_password_hash ~ '^[0-9a-f]{64}$')
);

alter table public.referral_payout_profiles enable row level security;
revoke all on public.referral_payout_profiles from public, anon, authenticated;
grant all on public.referral_payout_profiles to service_role;

create or replace function public.save_referral_cbe_payout_account(
    p_telegram_user_id bigint,
    p_account_details_ciphertext text,
    p_account_details_masked text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    profile public.referral_payout_profiles;
begin
    if p_telegram_user_id is null or p_telegram_user_id <= 0
       or length(coalesce(p_account_details_ciphertext, '')) < 16
       or length(coalesce(p_account_details_masked, '')) < 4 then
        raise exception 'invalid_cbe_payout_account';
    end if;

    insert into public.referral_payout_profiles as existing (
        telegram_user_id, payout_method, account_details_ciphertext, account_details_masked
    ) values (
        p_telegram_user_id, 'CBE', p_account_details_ciphertext, left(p_account_details_masked, 40)
    ) on conflict (telegram_user_id) do update set
        payout_method = 'CBE',
        account_details_ciphertext = excluded.account_details_ciphertext,
        account_details_masked = excluded.account_details_masked,
        updated_at = now()
    returning * into profile;

    return jsonb_build_object(
        'payout_method', profile.payout_method,
        'account_details_masked', profile.account_details_masked,
        'has_password', profile.withdrawal_password_hash is not null
    );
end;
$$;

create or replace function public.set_referral_withdrawal_password(
    p_telegram_user_id bigint,
    p_salt text,
    p_password_hash text
) returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if p_telegram_user_id is null or p_telegram_user_id <= 0
       or p_salt !~ '^[0-9a-f]{32}$'
       or p_password_hash !~ '^[0-9a-f]{64}$' then
        raise exception 'invalid_withdrawal_password_hash';
    end if;

    update public.referral_payout_profiles
       set withdrawal_password_salt = p_salt,
           withdrawal_password_hash = p_password_hash,
           failed_password_attempts = 0,
           password_locked_until = null,
           updated_at = now()
     where telegram_user_id = p_telegram_user_id;
    return found;
end;
$$;

create or replace function public.record_referral_withdrawal_password_attempt(
    p_telegram_user_id bigint,
    p_password_valid boolean
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    profile public.referral_payout_profiles;
    failures smallint;
begin
    select * into profile
      from public.referral_payout_profiles
     where telegram_user_id = p_telegram_user_id
     for update;
    if not found then
        return jsonb_build_object('outcome', 'PROFILE_NOT_FOUND');
    end if;
    if profile.password_locked_until > now() then
        return jsonb_build_object('outcome', 'LOCKED', 'locked_until', profile.password_locked_until);
    end if;

    if p_password_valid then
        update public.referral_payout_profiles
           set failed_password_attempts = 0,
               password_locked_until = null,
               updated_at = now()
         where telegram_user_id = p_telegram_user_id;
        return jsonb_build_object('outcome', 'OK');
    end if;

    failures := least(5, profile.failed_password_attempts + 1);
    update public.referral_payout_profiles
       set failed_password_attempts = failures,
           password_locked_until = case when failures >= 5 then now() + interval '30 minutes' else null end,
           updated_at = now()
     where telegram_user_id = p_telegram_user_id;
    return jsonb_build_object(
        'outcome', case when failures >= 5 then 'LOCKED' else 'INVALID' end,
        'attempts_remaining', greatest(0, 5 - failures),
        'locked_until', case when failures >= 5 then now() + interval '30 minutes' else null end
    );
end;
$$;

create or replace function public.request_cbe_referral_withdrawal(
    p_participant_id uuid,
    p_telegram_user_id bigint,
    p_amount numeric,
    p_currency text,
    p_idempotency_key uuid
) returns public.withdrawal_requests
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    profile public.referral_payout_profiles;
    result public.withdrawal_requests;
begin
    if upper(coalesce(p_currency, '')) <> 'ETB' then
        raise exception 'cbe_withdrawals_require_etb';
    end if;

    select * into profile
      from public.referral_payout_profiles
     where telegram_user_id = p_telegram_user_id
       and payout_method = 'CBE'
       and withdrawal_password_hash is not null
     for share;
    if not found then
        raise exception 'cbe_payout_account_or_password_required';
    end if;

    select * into result
      from public.request_referral_withdrawal(
          p_participant_id,
          p_telegram_user_id,
          p_amount,
          p_currency,
          'CBE',
          profile.account_details_ciphertext,
          profile.account_details_masked,
          p_idempotency_key
      );
    return result;
end;
$$;

revoke all on function public.save_referral_cbe_payout_account(bigint, text, text) from public, anon, authenticated;
revoke all on function public.set_referral_withdrawal_password(bigint, text, text) from public, anon, authenticated;
revoke all on function public.record_referral_withdrawal_password_attempt(bigint, boolean) from public, anon, authenticated;
revoke all on function public.request_cbe_referral_withdrawal(uuid, bigint, numeric, text, uuid) from public, anon, authenticated;
grant execute on function public.save_referral_cbe_payout_account(bigint, text, text) to service_role;
grant execute on function public.set_referral_withdrawal_password(bigint, text, text) to service_role;
grant execute on function public.record_referral_withdrawal_password_attempt(bigint, boolean) to service_role;
grant execute on function public.request_cbe_referral_withdrawal(uuid, bigint, numeric, text, uuid) to service_role;
