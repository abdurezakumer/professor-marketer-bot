from __future__ import annotations

from io import BytesIO
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from telegram import Bot

from app.config import Settings
from app.database.repositories import ContentRepository
from app.marketing.formatter import format_content
from app.publishing.worker import PublishingWorker


def _telethon_buttons(markup: Any) -> list[list[Any]] | None:
    if not markup:
        return None
    from telethon import Button

    rows: list[list[Any]] = []
    for row in markup.inline_keyboard:
        buttons = [Button.url(button.text, button.url) for button in row if button.url]
        if buttons:
            rows.append(buttons)
    return rows or None


async def _native_client(config: Settings):
    if not config.telegram_mtproto_configured:
        raise ValueError("Telegram native scheduling needs TELEGRAM_API_ID and TELEGRAM_API_HASH from my.telegram.org.")
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    client = TelegramClient(
        StringSession(), config.telegram_mtproto_api_id,
        config.telegram_api_hash.get_secret_value().strip(),
        system_version="Telegram Bot Publisher",
    )
    await client.start(bot_token=config.telegram_bot_token.get_secret_value())
    return client


async def schedule_post(
    config: Settings,
    content: ContentRepository,
    bot: Bot,
    post: dict[str, Any],
    scheduled_at: datetime,
    admin_id: int,
    *,
    worker_available: bool = False,
) -> dict[str, Any]:
    """Prefer Telegram's server-side queue; use the DB worker only when it can run."""
    if not config.telegram_mtproto_configured:
        if config.cron_secret.get_secret_value() or worker_available:
            result = await content.schedule(UUID(str(post["id"])), scheduled_at, admin_id)
            if not result:
                raise ValueError("Only an approved post can be scheduled.")
            return {**result, "scheduler_backend": "WORKER"}
        raise ValueError(
            "Vercel Cron is not configured. To schedule directly in Telegram, set TELEGRAM_API_ID and "
            "TELEGRAM_API_HASH from my.telegram.org in the deployment environment."
        )

    post_id = UUID(str(post["id"]))
    destination = config.telegram_channel_id.strip()
    if not destination:
        raise ValueError("TELEGRAM_CHANNEL_ID is not configured.")
    if scheduled_at.tzinfo is None:
        raise ValueError("Choose a valid date and time with a timezone.")
    if scheduled_at.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        raise ValueError("Choose a future date and time.")

    if post.get("campaign_id"):
        campaign_id = UUID(str(post["campaign_id"]))
        campaign = await content.referral_campaign(campaign_id)
        if not campaign or campaign.get("status") != "ACTIVE":
            raise ValueError("This referral campaign is no longer active; its post cannot be scheduled.")
        if not await content.referral_promotion_allowed(campaign_id, post_id):
            raise ValueError("This referral campaign has ended or reached its promotion limit.")

    # Mark the DB job as Telegram-backed in the same transaction that schedules it,
    # so a concurrently polling worker cannot race the native enqueue operation.
    job = await content.schedule_telegram(post_id, scheduled_at, admin_id)
    if not job:
        raise ValueError("Only an approved post can be scheduled.")

    native_ids: list[int] = []
    send_attempted = False
    try:
        worker = PublishingWorker(config, content, bot)
        bot_username = await worker._verify_channel(destination)
        content_data = post["structured_content"]
        image_file_id = content_data.get("image_file_id")
        messages = format_content(content_data, max_length=1024 if image_file_id else 4096)
        markup = _telethon_buttons(worker._call_to_action_keyboard(post, bot_username))
        client = await _native_client(config)
        try:
            peer = await client.get_input_entity(destination)
            image_bytes = None
            if image_file_id:
                telegram_file = await bot.get_file(image_file_id)
                image_buffer = BytesIO()
                await telegram_file.download_to_memory(out=image_buffer)
                image_bytes = image_buffer.getvalue()
                if not image_bytes:
                    raise ValueError("Telegram could not retrieve the generated post image.")
            for index, message in enumerate(messages):
                send_attempted = True
                buttons = markup if index == len(messages) - 1 else None
                if index == 0 and image_bytes:
                    image_file = BytesIO(image_bytes)
                    image_file.name = "post-image.png"
                    scheduled_message = await client.send_file(
                        peer,
                        image_file,
                        caption=message,
                        parse_mode="html",
                        buttons=buttons,
                        schedule=scheduled_at,
                    )
                else:
                    scheduled_message = await client.send_message(
                        peer,
                        message,
                        parse_mode="html",
                        link_preview=False,
                        buttons=buttons,
                        schedule=scheduled_at,
                    )
                native_ids.append(int(scheduled_message.id))
        finally:
            await client.disconnect()
        marked = await content.mark_telegram_scheduled(post_id, native_ids, admin_id)
        if not marked:
            raise RuntimeError("Telegram accepted the schedule, but the database could not record its message IDs.")
    except Exception as exc:
        if native_ids:
            try:
                await content.mark_telegram_scheduled(post_id, native_ids, admin_id)
            except Exception:
                pass
        if not send_attempted:
            await content.cancel_schedule(post_id, admin_id)
            raise
        # Telegram doesn't let bot accounts remove queued native schedules. A timeout
        # may also happen after the server accepted the request but before returning its ID.
        raise RuntimeError(
            "Telegram may have accepted all or part of this scheduled post, but the result is uncertain. "
            "It cannot be cancelled by the bot. Check the channel before retrying."
        ) from exc

    return {**job, "scheduler_backend": "TELEGRAM", "telegram_scheduled_message_ids": native_ids}


async def cancel_post_schedule(
    content: ContentRepository,
    post_id: UUID,
    admin_id: int,
) -> dict[str, Any] | None:
    job = await content.scheduled_job(post_id)
    if job and job.get("scheduler_backend") == "TELEGRAM":
        raise ValueError(
            "Telegram lets bot accounts queue native scheduled posts, but its API does not let bots "
            "cancel them. The scheduled post will publish at the selected time."
        )
    return await content.cancel_schedule(post_id, admin_id)
