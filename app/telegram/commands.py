from __future__ import annotations

from telegram import Bot, BotCommand, BotCommandScopeChat, BotCommandScopeDefault


_USER_COMMANDS = [
    BotCommand("start", "Open your dashboard"),
    BotCommand("help", "Browse help and support"),
    BotCommand("referrals", "Open your referral dashboard"),
    BotCommand("preferences", "Manage message preferences"),
    BotCommand("projects", "Open your projects"),
]
_ADMIN_COMMANDS = [
    BotCommand("admin", "Open the admin dashboard"),
    BotCommand("referraladmin", "Manage referral campaigns"),
    BotCommand("crm", "Open private customer tools"),
    BotCommand("health", "Check bot system status"),
    BotCommand("staffprojects", "Open assigned projects"),
    BotCommand("staffoffers", "Review project offers"),
]


async def configure_bot_commands(bot: Bot, admin_ids: frozenset[int] | set[int]) -> None:
    """Keep admin-only commands out of the default slash menu and user help."""
    await bot.set_my_commands(_USER_COMMANDS, scope=BotCommandScopeDefault())
    admin_commands = _USER_COMMANDS + _ADMIN_COMMANDS
    for admin_id in sorted(admin_ids):
        await bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
