from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, Forbidden, TelegramError

from app.academic_projects.repository import AcademicProjectRepository
from app.crm.repository import CRMRepository
from app.i18n import set_cached_language, translate, translate_markup

logger = logging.getLogger(__name__)


class AcademicProjectDraftExpiryWorker:
    """Deliver notices queued by Supabase's seven-day draft cleanup job."""

    def __init__(
        self,
        projects: AcademicProjectRepository,
        crm: CRMRepository,
        bot: Any,
        poll_interval_seconds: int = 300,
    ) -> None:
        self.projects = projects
        self.crm = crm
        self.bot = bot
        self.poll_interval_seconds = max(30, poll_interval_seconds)
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Project draft expiry notice delivery failed", extra={"error_type": type(exc).__name__})
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_interval_seconds)
            except TimeoutError:
                pass

    async def run_once(self) -> int:
        claim_token = str(uuid.uuid4())
        # Keep webhook-triggered batches bounded so they fit within the Vercel
        # function duration even when Telegram is slow to respond.
        notices = await self.projects.claim_expiry_notices(claim_token, limit=3, lease_seconds=300)
        delivered = 0
        for notice in notices:
            user_id = int(notice["telegram_user_id"])
            try:
                try:
                    language = await self.crm.language(user_id)
                    set_cached_language(user_id, language)
                except Exception:
                    pass
                text = self._message(notice)
                await self.bot.send_message(
                    chat_id=user_id,
                    text=translate(text, user_id),
                    parse_mode="HTML",
                    reply_markup=translate_markup(self._keyboard(notice), user_id),
                    disable_web_page_preview=True,
                    read_timeout=5,
                    write_timeout=5,
                    connect_timeout=3,
                )
            except Forbidden:
                logger.info("Project expiry notice skipped because the user blocked the bot")
                await self.projects.mark_expiry_notice_sent(str(notice["id"]), claim_token)
            except BadRequest as exc:
                logger.info("Project expiry notice was rejected by Telegram", extra={"error_type": type(exc).__name__})
                await self.projects.mark_expiry_notice_sent(str(notice["id"]), claim_token)
            except TelegramError as exc:
                logger.info("Project expiry notice will retry", extra={"error_type": type(exc).__name__})
            else:
                if await self.projects.mark_expiry_notice_sent(str(notice["id"]), claim_token):
                    delivered += 1
        return delivered

    @staticmethod
    def _message(notice: dict[str, Any]) -> str:
        code = escape(str(notice.get("project_code") or "your project"))
        if notice.get("notice_type") == "EXPIRING":
            return (
                f"⏳ <b>Draft reminder · {code}</b>\n\n"
                "This draft has been inactive for 6 days. It will be removed after 7 days without activity. "
                "Open <b>My Projects</b> and update or submit it if you want to keep working on it."
            )
        return (
            f"🗑 <b>Draft removed · {code}</b>\n\n"
            "This draft was removed after 7 days without activity. You can start a new project from your dashboard any time."
        )

    @staticmethod
    def _keyboard(notice: dict[str, Any]) -> InlineKeyboardMarkup:
        if notice.get("notice_type") == "EXPIRING":
            return InlineKeyboardMarkup([[
                InlineKeyboardButton("📁 My Projects", callback_data="project:list"),
            ]])
        return InlineKeyboardMarkup([[
            InlineKeyboardButton("✍️ Start a Project", callback_data="user:write"),
        ]])
