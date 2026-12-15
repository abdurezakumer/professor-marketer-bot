-- Check.et verification for system coin top-ups. Any inconclusive check remains
-- pending for admin review; only a fully matched receipt can credit coins.

alter table public.system_coin_topup_requests
    add column if not exists payment_input_type text not null default 'image',
    add column if not exists payment_input_text text,
    add column if not exists payment_input_fingerprint text,
    add column if not exists payment_check_et_verification_id bigint;

alter table public.system_coin_topup_requests
    drop constraint if exists system_coin_topup_requests_payment_input_type_check,
    add constraint system_coin_topup_requests_payment_input_type_check
        check (payment_input_type in ('image','pdf','text','url')),
    drop constraint if exists system_coin_topup_requests_payment_input_text_size_check,
    add constraint system_coin_topup_requests_payment_input_text_size_check
        check (payment_input_text is null or char_length(payment_input_text) <= 50000),
    drop constraint if exists system_coin_topup_requests_payment_input_fingerprint_check,
    add constraint system_coin_topup_requests_payment_input_fingerprint_check
        check (payment_input_fingerprint is null or payment_input_fingerprint ~ '^[a-f0-9]{64}$');

create unique index if not exists system_coin_topups_input_fingerprint_unique
    on public.system_coin_topup_requests(payment_input_fingerprint)
    where payment_input_fingerprint is not null;

drop function if exists public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint,text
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
    p_promo_code text,
    p_input_type text,
    p_input_text text,
    p_input_fingerprint text
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare
    request_id uuid;
    existing public.system_coin_topup_requests%rowtype;
    discount public.coin_discount_sessions%rowtype;
    payable numeric(18,2);
begin
    if p_telegram_user_id <= 0 or p_amount <= 0 or p_amount > 1000000000 then
        raise exception 'Invalid coin top-up amount.';
    end if;
    if p_provider is null or p_provider not in ('cbe','telebirr') then
        raise exception 'Unsupported payment provider.';
    end if;
    if p_input_type not in ('image','pdf','text','url') then
        raise exception 'Unsupported payment receipt type.';
    end if;
    if p_input_type in ('image','pdf') and (p_receipt_file_id is null or char_length(trim(p_receipt_file_id)) < 8) then
        raise exception 'The payment receipt file is required.';
    end if;
    if p_input_type = 'image' and (p_receipt_fingerprint is null or p_receipt_fingerprint !~ '^[a-f0-9]{64}$') then
        raise exception 'A valid receipt image fingerprint is required.';
    end if;
    if p_receipt_fingerprint is not null and p_receipt_fingerprint !~ '^[a-f0-9]{64}$' then
        raise exception 'Invalid receipt image fingerprint.';
    end if;
    if p_input_fingerprint is null or p_input_fingerprint !~ '^[a-f0-9]{64}$' then
        raise exception 'A valid payment input fingerprint is required.';
    end if;
    if p_input_text is not null and char_length(p_input_text) > 50000 then
        raise exception 'Receipt text is too long.';
    end if;
    if char_length(trim(coalesce(p_transaction_id,''))) not between 6 and 100
       or p_transaction_id !~ '^[A-Za-z0-9_-]+$' then
        raise exception 'A valid payment input reference is required.';
    end if;
    if char_length(trim(coalesce(p_payment_details,''))) not between 2 and 500 then
        raise exception 'Payment receipt details are required.';
    end if;
    if p_base_expected_amount_etb is null or p_base_expected_amount_etb <= 0 then
        raise exception 'The package ETB amount must be configured.';
    end if;
    if p_storage_channel_id is null or p_storage_message_id is null or p_storage_message_id <= 0 then
        raise exception 'The receipt must be saved in the private payment channel.';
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
            payment_verification_status,payment_verification_details,
            payment_input_type,payment_input_text,payment_input_fingerprint
        ) values (
            p_telegram_user_id,p_idempotency_key,round(p_amount,2),trim(p_payment_details),
            p_provider,trim(p_transaction_id),nullif(trim(coalesce(p_receipt_file_id,'')),''),
            p_receipt_fingerprint,payable,round(p_base_expected_amount_etb,2),
            case when discount.id is null then null else discount.id end,
            case when discount.id is null then null else discount.discount_percent end,
            case when discount.id is null then null else discount.promo_code end,
            p_storage_channel_id,p_storage_message_id,'NOT_CHECKED','Waiting for Check.et receipt verification.',
            p_input_type,nullif(p_input_text,''),p_input_fingerprint
        ) returning id into request_id;

        if p_input_type = 'image' then
            insert into public.payment_receipt_image_claims(
                fingerprint,payment_kind,payment_record_id,telegram_user_id
            ) values (p_receipt_fingerprint,'COIN_TOPUP',request_id,p_telegram_user_id);
        end if;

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

create or replace function public.record_check_et_system_coin_topup_verification(
    p_request_id uuid,
    p_http_status integer,
    p_response jsonb,
    p_expected_receiver_name text,
    p_expected_receiver_account text,
    p_max_age_hours integer
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare
    req public.system_coin_topup_requests%rowtype;
    receipt jsonb;
    checks jsonb;
    verification_code text;
    verification_ref text;
    verification_details text;
    amount_etb numeric(18,2);
    currency text;
    transaction_at timestamptz;
    check_et_record_id bigint;
    payer_name text;
    receiver_name text;
    receiver_account text;
    receiver_ok boolean := false;
    bank_ok boolean := false;
    account_ok boolean := true;
    verified_at_bank boolean := false;
    fully_matched boolean := false;
    duplicate_ref boolean := false;
    new_balance numeric(18,2);
    decision text := 'MANUAL_REVIEW';
begin
    if p_max_age_hours < 1 or p_max_age_hours > 720 then raise exception 'Invalid receipt age limit.'; end if;
    select * into req from public.system_coin_topup_requests where id=p_request_id for update;
    if not found then raise exception 'Top-up request not found.'; end if;
    if req.status <> 'PENDING' then
        select balance into new_balance from public.system_coin_wallets where telegram_user_id=req.telegram_user_id;
        return jsonb_build_object('id',req.id,'telegram_user_id',req.telegram_user_id,'amount',req.amount,
            'status',req.status,'balance',coalesce(new_balance,0),'verification_status',req.payment_verification_status);
    end if;

    receipt := coalesce(p_response #> '{data,receipt}','{}'::jsonb);
    checks := coalesce(p_response->'checks','{}'::jsonb);
    verification_code := coalesce(p_response->>'code','unknown');
    verification_ref := coalesce(
        nullif(p_response #>> '{data,transaction_number}',''),
        nullif(p_response #>> '{data,verification_id}','')
    );
    verification_details := left(
        'Check.et ' || verification_code ||
        case when nullif(p_response->>'message','') is not null then ': ' || left(p_response->>'message',350) else '' end,
        500
    );

    begin amount_etb := nullif(receipt->>'amount','')::numeric; exception when others then amount_etb := null; end;
    begin transaction_at := nullif(receipt->>'transaction_date','')::timestamptz; exception when others then transaction_at := null; end;
    begin check_et_record_id := nullif(p_response->>'verification_db_id','')::bigint; exception when others then check_et_record_id := null; end;
    currency := upper(coalesce(receipt->>'currency',''));
    payer_name := left(trim(coalesce(receipt->>'payer_name','')),150);
    receiver_name := left(trim(coalesce(receipt->>'receiver_name','')),150);
    receiver_account := left(trim(coalesce(receipt->>'receiver_account','')),80);
    receiver_ok := checks->>'receiver' = 'match';
    bank_ok := lower(coalesce(p_response #>> '{data,bank}','')) = req.payment_provider;
    if nullif(trim(coalesce(p_expected_receiver_account,'')),'') is not null then
        account_ok := regexp_replace(coalesce(receiver_account,''),'[^0-9]','','g') =
                      regexp_replace(trim(p_expected_receiver_account),'[^0-9]','','g');
    end if;
    verified_at_bank := p_http_status=200 and p_response->>'success'='true'
        and verification_code='verified' and checks->>'status'='pass';

    fully_matched := verified_at_bank and bank_ok and receiver_ok and account_ok
        and nullif(trim(coalesce(receiver_name,'')),'') is not null
        and nullif(trim(coalesce(p_expected_receiver_name,'')),'') is not null
        and regexp_replace(lower(coalesce(receiver_name,'')),'[^a-z0-9]','','g') =
            regexp_replace(lower(trim(coalesce(p_expected_receiver_name,''))),'[^a-z0-9]','','g')
        and amount_etb is not null and amount_etb >= req.payment_expected_amount_etb
        and currency='ETB' and transaction_at is not null
        and transaction_at >= now() - make_interval(hours => p_max_age_hours)
        and transaction_at <= now() + interval '5 minutes'
        and nullif(verification_ref,'') is not null;

    -- Reserve a bank reference whenever Check.et identifies one, including failed
    -- checks, so an amount/receiver mismatch cannot be resubmitted as another top-up.
    if verification_ref ~ '^[A-Za-z0-9_-]{6,100}$' then
        begin
            update public.system_coin_topup_requests
               set payment_transaction_id=left(verification_ref,100)
             where id=req.id;
        exception when unique_violation then
            fully_matched := false;
            duplicate_ref := true;
            verification_code := 'duplicate';
            verification_details := 'Check.et confirmed a payment reference already submitted to this wallet.';
        end;
    end if;

    if p_response->>'duplicate'='true' or verification_code='duplicate' then
        duplicate_ref := true;
    end if;
    if fully_matched then decision := 'VERIFIED';
    elsif duplicate_ref then decision := 'DUPLICATE';
    elsif verified_at_bank then
        verification_details := 'Check.et found the payment, but receiver, amount, currency, date, or reference checks need admin review.';
    end if;

    update public.system_coin_topup_requests
       set payment_verification_status=decision,
           payment_verification_details=verification_details,
           payment_verification_method='check_et',
           payment_check_et_verification_id=check_et_record_id,
           payment_amount_etb=amount_etb,
           payment_currency=nullif(currency,''),
           payment_transaction_at=transaction_at,
           payment_payer_name=nullif(payer_name,''),
           payment_receiver_name=nullif(receiver_name,''),
           payment_receiver_account=nullif(receiver_account,''),
           payment_verified_at=case when verified_at_bank then now() else null end,
           updated_at=now()
     where id=req.id;

    if fully_matched then
        insert into public.system_coin_wallets(telegram_user_id) values (req.telegram_user_id)
        on conflict (telegram_user_id) do nothing;
        update public.system_coin_wallets set balance=balance+req.amount,updated_at=now()
         where telegram_user_id=req.telegram_user_id returning balance into new_balance;
        insert into public.system_coin_ledger(
            telegram_user_id,topup_request_id,amount,balance_after,entry_type,note,created_by
        ) values (
            req.telegram_user_id,req.id,req.amount,new_balance,'TOPUP_CREDIT',
            'Check.et verified system coin top-up',0
        );
        update public.system_coin_topup_requests
           set status='APPROVED',decided_at=now(),decided_by=0,decision_source='AUTO_VERIFIED',
               payment_verification_details='Check.et verified receiver, amount, ETB currency, and receipt date.',
               updated_at=now()
         where id=req.id;
        return jsonb_build_object('id',req.id,'telegram_user_id',req.telegram_user_id,'amount',req.amount,
            'status','APPROVED','balance',new_balance,'verification_status','VERIFIED',
            'payment_amount_etb',amount_etb,'payment_transaction_id',verification_ref);
    end if;

    select balance into new_balance from public.system_coin_wallets where telegram_user_id=req.telegram_user_id;
    return jsonb_build_object('id',req.id,'telegram_user_id',req.telegram_user_id,'amount',req.amount,
        'status','PENDING','balance',coalesce(new_balance,0),'verification_status',decision,
        'verification_details',verification_details,'verification_code',verification_code);
end $$;

revoke all on function public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint,text,text,text,text
) from public,anon,authenticated;
revoke all on function public.record_check_et_system_coin_topup_verification(
    uuid,integer,jsonb,text,text,integer
) from public,anon,authenticated;
grant execute on function public.submit_system_coin_topup_receipt(
    bigint,numeric,text,text,text,text,text,uuid,numeric,bigint,bigint,text,text,text,text
) to service_role;
grant execute on function public.record_check_et_system_coin_topup_verification(
    uuid,integer,jsonb,text,text,integer
) to service_role;
