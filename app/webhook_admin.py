from __future__ import annotations

import argparse
import asyncio
import json
import sys

from telegram import Bot, Update

from app.config import get_settings
from app.telegram.commands import configure_bot_commands


async def _run(action: str) -> int:
    settings = get_settings()
    token = settings.telegram_bot_token.get_secret_value()
    bot = Bot(token)
    await bot.initialize()
    try:
        if action == "set":
            webhook_url = settings.telegram_webhook_url.strip()
            secret = settings.telegram_webhook_secret.get_secret_value()
            if not webhook_url or not secret:
                raise ValueError("Set TELEGRAM_WEBHOOK_URL and TELEGRAM_WEBHOOK_SECRET before enabling the webhook.")
            await bot.set_webhook(
                url=webhook_url,
                secret_token=secret,
                allowed_updates=Update.ALL_TYPES,
                max_connections=1,
                drop_pending_updates=False,
            )
            await configure_bot_commands(bot, settings.admin_ids)
        elif action == "commands":
            await configure_bot_commands(bot, settings.admin_ids)
        elif action == "delete":
            await bot.delete_webhook(drop_pending_updates=False)

        info = await bot.get_webhook_info()
        print(json.dumps({
            "url": info.url,
            "pending_update_count": info.pending_update_count,
            "max_connections": info.max_connections,
            "allowed_updates": info.allowed_updates,
            "last_error_date": info.last_error_date.isoformat() if info.last_error_date else None,
            "last_error_message": info.last_error_message,
        }, indent=2))
        return 0
    finally:
        await bot.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage this bot's Telegram webhook.")
    parser.add_argument("action", choices=("set", "commands", "info", "delete"))
    args = parser.parse_args()
    try:
        exit_code = asyncio.run(_run(args.action))
    except Exception as exc:
        print(f"Webhook operation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
