from __future__ import annotations

import asyncio
import logging
from typing import Any

from telegram import Bot
from telegram.error import TelegramError

from app.config import Settings
from app.referrals.service import ReferralService

logger = logging.getLogger(__name__)


class ReferralLifecycleWorker:
    def __init__(self, config: Settings, service: ReferralService, bot: Bot) -> None:
        self.config = config
        self.service = service
        self.bot = bot
        self._stop = asyncio.Event()
        self.last_error: str | None = None

    async def run(self) -> None:
        logger.info("Referral campaign lifecycle worker started")
        try:
            while not self._stop.is_set():
                try:
                    await self.run_once()
                except Exception as exc:
                    self.last_error = type(exc).__name__
                    logger.exception("Referral campaign lifecycle iteration failed")
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.config.scheduler_poll_interval_seconds)
                except TimeoutError:
                    pass
        finally:
            logger.info("Referral campaign lifecycle worker stopped")

    def stop(self) -> None:
        self._stop.set()

    async def run_once(self) -> list[dict[str, Any]]:
        commission_jobs = await self.service.process_coin_topup_commission_jobs()
        for job in commission_jobs:
            if job.get("outcome") == "RETRY":
                logger.warning("Top-up referral commission will retry", extra={
                    "request_id": str(job.get("topup_request_id") or ""),
                })
                continue
            try:
                await self.service.notify_coin_topup_commission(job["topup_request_id"])
            except Exception as exc:
                logger.info("Top-up referral notification could not be sent", extra={
                    "error_type": type(exc).__name__,
                })
        project_jobs = await self.service.process_project_coin_commission_jobs()
        for job in project_jobs:
            if job.get("outcome") == "RETRY":
                logger.warning("Project coin referral commission will retry", extra={
                    "project_id": str(job.get("academic_project_id") or ""),
                })
                continue
            try:
                await self.service.notify_project_coin_payment_reward(job.get("commission_result"))
            except Exception as exc:
                logger.info("Project coin referral notification could not be sent", extra={
                    "error_type": type(exc).__name__,
                })
        events = await self.service.campaign_lifecycle()
        self.last_error = None
        for event in events:
            if event.get("event_type") == "BUDGET_THRESHOLD_80":
                message = f"Referral campaign {event.get('campaign_name')} has used at least 80% of its reward budget. Review liabilities and campaign status in Referral Management."
            else:
                message = f"Referral campaign {event.get('campaign_name')} changed to {event.get('status')} ({event.get('event_type')})."
            for admin_id in self.config.admin_ids:
                try:
                    await self.bot.send_message(chat_id=admin_id, text=message)
                except TelegramError:
                    logger.info("Unable to notify administrator about a campaign lifecycle event", extra={"admin_id": admin_id})
        return events
