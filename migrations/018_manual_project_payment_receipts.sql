-- External academic-project quotations require an image receipt and admin review.
alter table public.academic_projects
    add column if not exists payment_receipt_file_id text,
    add column if not exists payment_receipt_fingerprint text,
    add column if not exists payment_receipt_storage_channel_id bigint,
    add column if not exists payment_receipt_storage_message_id bigint,
    add column if not exists payment_receipt_status text not null default 'NOT_SUBMITTED',
    add column if not exists payment_receipt_note text,
    add column if not exists payment_receipt_submitted_at timestamptz,
    add column if not exists payment_receipt_decided_at timestamptz,
    add column if not exists payment_receipt_decided_by bigint,
    drop constraint if exists academic_projects_payment_receipt_status_check,
    add constraint academic_projects_payment_receipt_status_check
        check (payment_receipt_status in ('NOT_SUBMITTED','PENDING','APPROVED','REJECTED')),
    drop constraint if exists academic_projects_payment_receipt_fingerprint_check,
    add constraint academic_projects_payment_receipt_fingerprint_check
        check (payment_receipt_fingerprint is null or payment_receipt_fingerprint ~ '^[a-f0-9]{64}$'),
    drop constraint if exists academic_projects_payment_receipt_status_consistency_check,
    add constraint academic_projects_payment_receipt_status_consistency_check
        check (
            (payment_receipt_status = 'NOT_SUBMITTED' and payment_receipt_file_id is null
                and payment_receipt_fingerprint is null and payment_receipt_storage_channel_id is null
                and payment_receipt_storage_message_id is null and payment_receipt_submitted_at is null
                and payment_receipt_decided_at is null and payment_receipt_decided_by is null)
            or (payment_receipt_status = 'PENDING' and payment_receipt_file_id is not null and payment_receipt_fingerprint is not null
                and payment_receipt_storage_channel_id is not null and payment_receipt_storage_message_id is not null
                and payment_receipt_submitted_at is not null and payment_receipt_decided_at is null and payment_receipt_decided_by is null)
            or (payment_receipt_status in ('APPROVED','REJECTED') and payment_receipt_file_id is not null
                and payment_receipt_fingerprint is not null and payment_receipt_storage_channel_id is not null
                and payment_receipt_storage_message_id is not null and payment_receipt_submitted_at is not null
                and payment_receipt_decided_at is not null and payment_receipt_decided_by is not null)
        );

create unique index if not exists academic_projects_payment_receipt_fingerprint_unique
    on public.academic_projects(payment_receipt_fingerprint)
    where payment_receipt_fingerprint is not null;

create or replace function public.submit_academic_project_payment_receipt(
    p_project uuid,
    p_telegram_user_id bigint,
    p_receipt_file_id text,
    p_receipt_fingerprint text,
    p_storage_channel_id bigint,
    p_storage_message_id bigint
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare project_row public.academic_projects;
begin
    if p_project is null or p_telegram_user_id is null or p_telegram_user_id <= 0 then
        raise exception 'Invalid project receipt submitter.';
    end if;
    if p_receipt_file_id is null or char_length(trim(p_receipt_file_id)) < 8 then
        raise exception 'A receipt image is required.';
    end if;
    if p_receipt_fingerprint is null or p_receipt_fingerprint !~ '^[a-f0-9]{64}$' then
        raise exception 'A valid receipt image fingerprint is required.';
    end if;
    if p_storage_channel_id is null or p_storage_message_id is null or p_storage_message_id <= 0 then
        raise exception 'The receipt image must be stored in the project file channel.';
    end if;

    select * into project_row from public.academic_projects
     where id=p_project and telegram_user_id=p_telegram_user_id for update;
    if not found then raise exception 'Academic project not found.'; end if;
    if project_row.status <> 'AWAITING_PAYMENT' or project_row.quoted_amount is null then
        raise exception 'This project is not waiting for a quotation payment.';
    end if;
    if project_row.payment_receipt_status = 'PENDING' then
        return jsonb_build_object('outcome','RECEIPT_ALREADY_PENDING','project',to_jsonb(project_row));
    end if;
    if exists(select 1 from public.payment_receipt_image_claims where fingerprint=p_receipt_fingerprint) then
        return jsonb_build_object('outcome','DUPLICATE_RECEIPT');
    end if;

    begin
        update public.academic_projects set
            payment_receipt_file_id=trim(p_receipt_file_id),
            payment_receipt_fingerprint=p_receipt_fingerprint,
            payment_receipt_storage_channel_id=p_storage_channel_id,
            payment_receipt_storage_message_id=p_storage_message_id,
            payment_receipt_status='PENDING',
            payment_receipt_note=null,
            payment_receipt_submitted_at=now(),
            payment_receipt_decided_at=null,
            payment_receipt_decided_by=null,
            updated_at=now()
         where id=p_project returning * into project_row;
        insert into public.payment_receipt_image_claims(
            fingerprint,payment_kind,payment_record_id,telegram_user_id
        ) values (p_receipt_fingerprint,'ACADEMIC_PROJECT',p_project,p_telegram_user_id);
    exception when unique_violation then
        return jsonb_build_object('outcome','DUPLICATE_RECEIPT');
    end;
    insert into public.academic_project_events(project_id,actor_telegram_user_id,event_type,details)
    values(p_project,p_telegram_user_id,'PAYMENT_RECEIPT_SUBMITTED',jsonb_build_object(
        'quoted_amount',project_row.quoted_amount,'currency',project_row.quote_currency
    ));
    return jsonb_build_object('outcome','RECEIPT_PENDING','project',to_jsonb(project_row));
end;
$$;

-- Direct confirmation can only run after the receipt review function approves an image.
create or replace function public.academic_project_confirm_payment(
    p_project uuid,
    p_admin bigint,
    p_max_reward_percentage numeric,
    p_risk_review_enabled boolean
)
returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare project_row public.academic_projects; commission_result jsonb;
begin
    if p_admin is null or p_admin <= 0 then raise exception 'invalid_payment_confirmation_actor'; end if;
    select * into project_row from public.academic_projects where id=p_project for update;
    if not found then raise exception 'academic_project_not_found'; end if;
    if project_row.status = 'PAID' then
        return jsonb_build_object('outcome','ALREADY_PAID','project',to_jsonb(project_row),
            'commission',jsonb_build_object('outcome','DUPLICATE_EVENT'));
    end if;
    if project_row.status <> 'AWAITING_PAYMENT' or project_row.quoted_amount is null then
        raise exception 'academic_project_not_awaiting_payment';
    end if;
    if project_row.payment_receipt_status <> 'APPROVED' or project_row.payment_receipt_file_id is null then
        raise exception 'academic_project_payment_receipt_not_approved';
    end if;

    update public.academic_projects set status='PAID',updated_at=now()
     where id=project_row.id returning * into project_row;
    insert into public.academic_project_events(project_id,actor_telegram_user_id,event_type,details)
    values(project_row.id,p_admin,'PAYMENT_MANUALLY_CONFIRMED',jsonb_build_object(
        'amount',project_row.quoted_amount,'currency',project_row.quote_currency,
        'confirmation','administrator_reviewed_receipt_image'
    ));
    commission_result := public.process_verified_referral_payment(
        jsonb_build_object(
            'payment_id','academic-project:' || project_row.id::text || ':payment-v1',
            'order_id',project_row.project_code,'customer_id',project_row.customer_id::text,
            'customer_telegram_user_id',project_row.telegram_user_id,
            'amount_received',project_row.quoted_amount,'currency',upper(project_row.quote_currency),
            'payment_status','VERIFIED','refund_status','NOT_REFUNDED','verified_at',now(),
            'service_key',project_row.service_type,'is_first_time_customer',false
        ),p_max_reward_percentage,p_risk_review_enabled
    );
    return jsonb_build_object('outcome','PAYMENT_CONFIRMED','project',to_jsonb(project_row),
        'commission',coalesce(commission_result,jsonb_build_object('outcome','NO_REWARD')));
end;
$$;

create or replace function public.review_academic_project_payment_receipt(
    p_project uuid,
    p_admin bigint,
    p_decision text,
    p_review_note text,
    p_max_reward_percentage numeric,
    p_risk_review_enabled boolean
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare project_row public.academic_projects; result jsonb;
begin
    if p_admin is null or p_admin <= 0 or p_decision is null or p_decision not in ('APPROVE','REJECT') then
        raise exception 'Invalid payment receipt decision.';
    end if;
    if p_review_note is not null and char_length(p_review_note) > 500 then
        raise exception 'Payment receipt review note is too long.';
    end if;
    select * into project_row from public.academic_projects where id=p_project for update;
    if not found then raise exception 'Academic project not found.'; end if;
    if project_row.status <> 'AWAITING_PAYMENT' or project_row.payment_receipt_status <> 'PENDING'
       or project_row.payment_receipt_file_id is null then
        raise exception 'There is no pending image receipt to review.';
    end if;

    if p_decision = 'REJECT' then
        update public.academic_projects set payment_receipt_status='REJECTED',
            payment_receipt_note=nullif(trim(p_review_note),''),payment_receipt_decided_at=now(),
            payment_receipt_decided_by=p_admin,updated_at=now()
         where id=p_project returning * into project_row;
        insert into public.academic_project_events(project_id,actor_telegram_user_id,event_type,details)
        values(p_project,p_admin,'PAYMENT_RECEIPT_REJECTED',jsonb_build_object('note',project_row.payment_receipt_note));
        return jsonb_build_object('outcome','RECEIPT_REJECTED','project',to_jsonb(project_row),
            'commission',jsonb_build_object('outcome','NO_REWARD'));
    end if;

    update public.academic_projects set payment_receipt_status='APPROVED',
        payment_receipt_note=nullif(trim(p_review_note),''),payment_receipt_decided_at=now(),
        payment_receipt_decided_by=p_admin,updated_at=now()
     where id=p_project;
    insert into public.academic_project_events(project_id,actor_telegram_user_id,event_type,details)
    values(p_project,p_admin,'PAYMENT_RECEIPT_APPROVED',jsonb_build_object('note',nullif(trim(p_review_note),'')));
    result := public.academic_project_confirm_payment(p_project,p_admin,p_max_reward_percentage,p_risk_review_enabled);
    return result;
end;
$$;

revoke all on function public.submit_academic_project_payment_receipt(uuid,bigint,text,text,bigint,bigint) from public,anon,authenticated;
revoke all on function public.academic_project_confirm_payment(uuid,bigint,numeric,boolean) from public,anon,authenticated;
revoke all on function public.review_academic_project_payment_receipt(uuid,bigint,text,text,numeric,boolean) from public,anon,authenticated;
grant execute on function public.submit_academic_project_payment_receipt(uuid,bigint,text,text,bigint,bigint) to service_role;
grant execute on function public.academic_project_confirm_payment(uuid,bigint,numeric,boolean) to service_role;
grant execute on function public.review_academic_project_payment_receipt(uuid,bigint,text,text,numeric,boolean) to service_role;
