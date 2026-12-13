-- Admin-created, AI-promoted discount sessions for system coin top-ups.
create table if not exists public.coin_discount_sessions (
    id uuid primary key default gen_random_uuid(),
    promo_code text not null unique check (promo_code ~ '^[A-Z0-9][A-Z0-9-]{5,30}$'),
    discount_percent numeric(5,2) not null check (discount_percent > 0 and discount_percent < 100),
    reason text not null check (char_length(trim(reason)) between 3 and 500),
    status text not null default 'PREPARING'
        check (status in ('PREPARING','ACTIVE','ENDED','FAILED')),
    content_post_id uuid references public.content_posts(id) on delete set null,
    created_by bigint not null check (created_by > 0),
    created_at timestamptz not null default now(),
    activated_at timestamptz,
    ended_at timestamptz,
    ended_by bigint
);
create index if not exists coin_discount_sessions_history_idx
    on public.coin_discount_sessions(created_at desc);
create unique index if not exists coin_discount_sessions_single_open_idx
    on public.coin_discount_sessions ((true)) where status in ('PREPARING','ACTIVE');

alter table public.coin_discount_sessions enable row level security;
revoke all on public.coin_discount_sessions from public,anon,authenticated;
grant select on public.coin_discount_sessions to service_role;

alter table public.system_coin_topup_requests
    add column if not exists payment_base_amount_etb numeric(18,2),
    add column if not exists coin_discount_session_id uuid references public.coin_discount_sessions(id) on delete set null,
    add column if not exists coin_discount_percent numeric(5,2),
    add column if not exists coin_discount_code text;
alter table public.system_coin_topup_requests
    drop constraint if exists system_coin_topups_discount_percent_check,
    add constraint system_coin_topups_discount_percent_check
        check (coin_discount_percent is null or (coin_discount_percent > 0 and coin_discount_percent < 100));

create or replace function public.begin_coin_discount_session(
    p_promo_code text,
    p_discount_percent numeric,
    p_reason text,
    p_admin_telegram_user_id bigint
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare created public.coin_discount_sessions%rowtype;
begin
    if p_admin_telegram_user_id <= 0 then raise exception 'Invalid administrator.'; end if;
    if p_discount_percent is null or p_discount_percent <= 0 or p_discount_percent >= 100 then
        raise exception 'Discount must be greater than 0 and less than 100 percent.';
    end if;
    if char_length(trim(coalesce(p_reason,''))) not between 3 and 500 then
        raise exception 'Enter a discount reason between 3 and 500 characters.';
    end if;
    if p_promo_code is null or upper(trim(p_promo_code)) !~ '^[A-Z0-9][A-Z0-9-]{5,30}$' then
        raise exception 'Generated promo code is invalid.';
    end if;

    -- Recover only abandoned generation attempts after a process crash.
    update coin_discount_sessions set status='FAILED'
      where status='PREPARING' and created_at < now() - interval '30 minutes';

    insert into coin_discount_sessions(promo_code,discount_percent,reason,status,created_by)
    values (upper(trim(p_promo_code)),round(p_discount_percent,2),trim(p_reason),'PREPARING',p_admin_telegram_user_id)
    returning * into created;
    return to_jsonb(created);
exception when unique_violation then
    raise exception 'A discount session is already active or being generated, or the generated promo code already exists.';
end $$;

create or replace function public.activate_coin_discount_session(
    p_session_id uuid,
    p_content_post_id uuid
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare updated public.coin_discount_sessions%rowtype;
begin
    update coin_discount_sessions
       set status='ACTIVE',content_post_id=p_content_post_id,activated_at=now()
     where id=p_session_id and status='PREPARING'
     returning * into updated;
    if not found then raise exception 'This discount session is no longer preparing.'; end if;
    return to_jsonb(updated);
end $$;

create or replace function public.fail_coin_discount_session(
    p_session_id uuid,
    p_content_post_id uuid default null
) returns boolean
language plpgsql security definer set search_path = public, pg_temp as $$
begin
    update coin_discount_sessions
       set status='FAILED',content_post_id=coalesce(p_content_post_id,content_post_id)
     where id=p_session_id and status='PREPARING';
    return found;
end $$;

create or replace function public.end_coin_discount_session(
    p_session_id uuid,
    p_admin_telegram_user_id bigint
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare updated public.coin_discount_sessions%rowtype;
begin
    if p_admin_telegram_user_id <= 0 then raise exception 'Invalid administrator.'; end if;
    update coin_discount_sessions
       set status='ENDED',ended_at=now(),ended_by=p_admin_telegram_user_id
     where id=p_session_id and status in ('ACTIVE','PREPARING')
     returning * into updated;
    if not found then raise exception 'This discount session is already ended or unavailable.'; end if;
    return to_jsonb(updated);
end $$;

revoke all on function public.begin_coin_discount_session(text,numeric,text,bigint) from public,anon,authenticated;
revoke all on function public.activate_coin_discount_session(uuid,uuid) from public,anon,authenticated;
revoke all on function public.fail_coin_discount_session(uuid,uuid) from public,anon,authenticated;
revoke all on function public.end_coin_discount_session(uuid,bigint) from public,anon,authenticated;
grant execute on function public.begin_coin_discount_session(text,numeric,text,bigint) to service_role;
grant execute on function public.activate_coin_discount_session(uuid,uuid) to service_role;
grant execute on function public.fail_coin_discount_session(uuid,uuid) to service_role;
grant execute on function public.end_coin_discount_session(uuid,bigint) to service_role;

-- The database checks the live session again while saving the receipt request,
-- then keeps the payable amount and discount terms as an immutable snapshot.
drop function if exists public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint
);
create or replace function public.submit_system_coin_topup_receipt(
    p_telegram_user_id bigint,
    p_amount numeric,
    p_provider text,
    p_transaction_id text,
    p_payment_details text,
    p_receipt_file_id text,
    p_receipt_fingerprint text,
    p_idempotency_key uuid,
    p_base_expected_amount_etb numeric,
    p_storage_channel_id bigint,
    p_storage_message_id bigint,
    p_promo_code text default null
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare request_id uuid; existing public.system_coin_topup_requests%rowtype;
    discount public.coin_discount_sessions%rowtype; payable numeric(18,2);
begin
    if p_telegram_user_id <= 0 or p_amount <= 0 or p_amount > 1000000000 then
        raise exception 'Invalid coin top-up amount.';
    end if;
    if p_provider is null or p_provider not in ('cbe','telebirr') then raise exception 'Unsupported payment provider.'; end if;
    if p_receipt_file_id is null or char_length(trim(p_receipt_file_id)) < 8 then
        raise exception 'A receipt image is required for top-up review.';
    end if;
    if p_receipt_fingerprint is null or p_receipt_fingerprint !~ '^[a-f0-9]{64}$' then
        raise exception 'A valid receipt image fingerprint is required.';
    end if;
    if p_transaction_id is null or p_transaction_id !~ '^[A-Za-z0-9_-]{6,100}$' then
        raise exception 'A valid receipt reference is required.';
    end if;
    if p_transaction_id like 'IMG-%' and p_transaction_id <> ('IMG-' || upper(substr(p_receipt_fingerprint,1,32))) then
        raise exception 'Image receipt reference does not match the uploaded image.';
    end if;
    if char_length(trim(coalesce(p_payment_details,''))) not between 2 and 500 then
        raise exception 'Receipt details are required.';
    end if;
    if p_base_expected_amount_etb is null or p_base_expected_amount_etb <= 0 then
        raise exception 'The package ETB amount must be configured.';
    end if;
    if p_storage_channel_id is null or p_storage_message_id is null or p_storage_message_id <= 0 then
        raise exception 'The receipt image must be stored in the private payment-receipt channel.';
    end if;
    if p_idempotency_key is null then raise exception 'An idempotency key is required.'; end if;

    payable := round(p_base_expected_amount_etb,2);
    if nullif(trim(coalesce(p_promo_code,'')),'') is not null then
        select * into discount from coin_discount_sessions
         where promo_code=upper(trim(p_promo_code)) and status='ACTIVE' for update;
        if not found then raise exception 'That promo code is invalid or the discount session has ended.'; end if;
        payable := round(payable * (100-discount.discount_percent)/100,2);
        if payable < 0.01 then raise exception 'The discount leaves no payable amount.'; end if;
    end if;

    insert into system_coin_wallets(telegram_user_id) values (p_telegram_user_id)
    on conflict (telegram_user_id) do nothing;
    begin
        insert into system_coin_topup_requests(
            telegram_user_id,idempotency_key,amount,payment_details,
            payment_provider,payment_transaction_id,payment_receipt_file_id,
            payment_receipt_fingerprint,payment_expected_amount_etb,payment_base_amount_etb,
            coin_discount_session_id,coin_discount_percent,coin_discount_code,
            payment_receipt_storage_channel_id,payment_receipt_storage_message_id,
            payment_verification_status,payment_verification_details
        ) values (
            p_telegram_user_id,p_idempotency_key,round(p_amount,2),trim(p_payment_details),
            p_provider,p_transaction_id,trim(p_receipt_file_id),p_receipt_fingerprint,
            payable,round(p_base_expected_amount_etb,2),
            case when discount.id is null then null else discount.id end,
            case when discount.id is null then null else discount.discount_percent end,
            case when discount.id is null then null else discount.promo_code end,
            p_storage_channel_id,p_storage_message_id,'NOT_CHECKED','Awaiting manual image receipt review.'
        ) returning id into request_id;
        insert into public.payment_receipt_image_claims(fingerprint,payment_kind,payment_record_id,telegram_user_id)
        values (p_receipt_fingerprint,'COIN_TOPUP',request_id,p_telegram_user_id);
        return jsonb_build_object('id',request_id,'duplicate',false,'status','PENDING',
            'amount',round(p_amount,2),'payment_base_amount_etb',round(p_base_expected_amount_etb,2),
            'payment_expected_amount_etb',payable,'coin_discount_session_id',discount.id,
            'coin_discount_percent',discount.discount_percent,'coin_discount_code',discount.promo_code,
            'storage_channel_id',p_storage_channel_id,'storage_message_id',p_storage_message_id);
    exception when unique_violation then
        select * into existing from system_coin_topup_requests where idempotency_key=p_idempotency_key;
        if found then
            return jsonb_build_object('id',existing.id,'duplicate',false,'status',existing.status,
                'amount',existing.amount,'payment_base_amount_etb',existing.payment_base_amount_etb,
                'payment_expected_amount_etb',existing.payment_expected_amount_etb,
                'coin_discount_session_id',existing.coin_discount_session_id,
                'coin_discount_percent',existing.coin_discount_percent,'coin_discount_code',existing.coin_discount_code,
                'storage_channel_id',existing.payment_receipt_storage_channel_id,
                'storage_message_id',existing.payment_receipt_storage_message_id);
        end if;
        return jsonb_build_object('id',null,'duplicate',true,'status','DUPLICATE');
    end;
end $$;

revoke all on function public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint,text
) from public,anon,authenticated;
grant execute on function public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint,text
) to service_role;
