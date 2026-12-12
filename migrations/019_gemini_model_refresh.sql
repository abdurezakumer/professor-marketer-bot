-- Replace Gemini 2.5 selections with the current free-tier Flash-Lite model.
-- Gemini 2.5 Flash and Pro were shut down on 2026-12-01.

insert into public.ai_model_catalog (
    provider_key,
    model_id,
    display_name,
    enabled,
    availability_status,
    supports_structured_output,
    supports_content_generation,
    max_output_tokens,
    last_verified_at,
    metadata
) values (
    'gemini',
    'gemini-3.5-flash-lite',
    'Gemini 3.5 Flash-Lite',
    true,
    'AVAILABLE',
    true,
    true,
    8192,
    '2026-12-12T00:00:00Z',
    '{"catalog_checked_on":"2026-12-12","source":"https://ai.google.dev/gemini-api/docs/models","replacement_for":["gemini-2.5-flash","gemini-2.5-pro"],"note":"Stable, cost-efficient model with free-tier token pricing."}'::jsonb
)
on conflict (provider_key, model_id) do update set
    display_name = excluded.display_name,
    enabled = true,
    availability_status = 'AVAILABLE',
    supports_structured_output = true,
    supports_content_generation = true,
    max_output_tokens = excluded.max_output_tokens,
    last_verified_at = excluded.last_verified_at,
    metadata = excluded.metadata,
    updated_at = now();

update public.ai_model_catalog
set enabled = false,
    availability_status = 'DISABLED',
    updated_at = now(),
    metadata = metadata || jsonb_build_object(
        'disabled_on', '2026-12-12',
        'note', 'Gemini 2.5 model access ended; use gemini-3.5-flash-lite.'
    )
where provider_key = 'gemini'
  and model_id in ('gemini-2.5-flash', 'gemini-2.5-pro');

update public.ai_provider_settings
set active_model_id = 'gemini-3.5-flash-lite',
    active_model_display_name = 'Gemini 3.5 Flash-Lite',
    updated_at = now()
where active_provider = 'gemini'
  and active_model_id in ('gemini-2.5-flash', 'gemini-2.5-pro');
