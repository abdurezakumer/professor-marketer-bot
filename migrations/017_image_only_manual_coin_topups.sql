-- Coin top-ups require a receipt image and are always decided by an admin.
-- Remove the service-role RPC that could auto-credit provider-verified receipts.
drop function if exists public.record_system_coin_topup_verification(
    uuid,text,text,text,boolean,boolean,numeric,text,timestamptz,text,text,text,text,text,numeric,integer
);

-- Replace the submit RPC with an image-only, fingerprinted receipt request.
drop function if exists public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid
);

alter table public.system_coin_topup_requests
    add column if not exists payment_receipt_storage_channel_id bigint,
    add column if not exists payment_receipt_storage_message_id bigint;

-- Shared fingerprint registry prevents an exact receipt image being reused
-- for a wallet top-up and an academic project quotation.
create table if not exists public.payment_receipt_image_claims (
    fingerprint text primary key check (fingerprint ~ '^[a-f0-9]{64}$'),
    payment_kind text not null check (payment_kind in ('COIN_TOPUP','ACADEMIC_PROJECT')),
    payment_record_id uuid not null,
    telegram_user_id bigint not null check (telegram_user_id > 0),
    claimed_at timestamptz not null default now(),
    unique (payment_kind,payment_record_id)
);
revoke all on table public.payment_receipt_image_claims from public,anon,authenticated;
insert into public.payment_receipt_image_claims(fingerprint,payment_kind,payment_record_id,telegram_user_id)
select payment_receipt_fingerprint,'COIN_TOPUP',id,telegram_user_id
  from public.system_coin_topup_requests
 where payment_receipt_fingerprint ~ '^[a-f0-9]{64}$'
on conflict do nothing;

create or replace function public.submit_system_coin_topup_receipt(
    p_telegram_user_id bigint,
    p_amount numeric,
    p_provider text,
    p_transaction_id text,
    p_payment_details text,
    p_receipt_file_id text,
    p_receipt_fingerprint text,
    p_idempotency_key uuid,
    p_expected_amount_etb numeric,
    p_storage_channel_id bigint,
    p_storage_message_id bigint
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare request_id uuid; existing_status text; existing_channel bigint; existing_message bigint;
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
    if p_transaction_id like 'IMG-%'
       and p_transaction_id <> ('IMG-' || upper(substr(p_receipt_fingerprint,1,32))) then
        raise exception 'Image receipt reference does not match the uploaded image.';
    end if;
    if char_length(trim(coalesce(p_payment_details,''))) not between 2 and 500 then
        raise exception 'Receipt details are required.';
    end if;
    if p_expected_amount_etb is null or p_expected_amount_etb <= 0 then
        raise exception 'The package ETB amount must be configured.';
    end if;
    if p_storage_channel_id is null or p_storage_message_id is null or p_storage_message_id <= 0 then
        raise exception 'The receipt image must be stored in the private payment-receipt channel.';
    end if;
    if p_idempotency_key is null then raise exception 'An idempotency key is required.'; end if;

    insert into system_coin_wallets(telegram_user_id) values (p_telegram_user_id)
    on conflict (telegram_user_id) do nothing;
    -- A single image fingerprint is reserved across every payment workflow.
    -- The nested block rolls back both inserts if the receipt was used before.
    begin
        insert into system_coin_topup_requests(
            telegram_user_id,idempotency_key,amount,payment_details,
            payment_provider,payment_transaction_id,payment_receipt_file_id,
            payment_receipt_fingerprint,payment_expected_amount_etb,
            payment_receipt_storage_channel_id,payment_receipt_storage_message_id,
            payment_verification_status,payment_verification_details
        ) values (
            p_telegram_user_id,p_idempotency_key,round(p_amount,2),trim(p_payment_details),
            p_provider,p_transaction_id,trim(p_receipt_file_id),p_receipt_fingerprint,
            round(p_expected_amount_etb,2),p_storage_channel_id,p_storage_message_id,
            'NOT_CHECKED','Awaiting manual image receipt review.'
        ) returning id into request_id;
        insert into public.payment_receipt_image_claims(
            fingerprint,payment_kind,payment_record_id,telegram_user_id
        ) values (p_receipt_fingerprint,'COIN_TOPUP',request_id,p_telegram_user_id);
        return jsonb_build_object('id',request_id,'duplicate',false,'status','PENDING',
            'storage_channel_id',p_storage_channel_id,'storage_message_id',p_storage_message_id);
    exception when unique_violation then
        select id,status,payment_receipt_storage_channel_id,payment_receipt_storage_message_id
          into request_id,existing_status,existing_channel,existing_message
          from system_coin_topup_requests where idempotency_key=p_idempotency_key;
        if found then
            return jsonb_build_object('id',request_id,'duplicate',false,'status',existing_status,
                'storage_channel_id',existing_channel,'storage_message_id',existing_message);
        end if;
        return jsonb_build_object('id',null,'duplicate',true,'status','DUPLICATE');
    end;
end $$;

revoke all on function public.submit_system_coin_topup_receipt(bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint)
    from public,anon,authenticated;
grant execute on function public.submit_system_coin_topup_receipt(bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint)
    to service_role;
