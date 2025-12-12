from aiogram import Bot
from aiogram.enums.parse_mode import ParseMode

from app.db.config.env import AppConfig


def create_bot(config: AppConfig) -> Bot:
    # В aiogram 3.2.0 DefaultBotProperties может отсутствовать
    # Используем параметры напрямую
    try:
        from aiogram.client.default import DefaultBotProperties
        return Bot(
            token=config.telegram.bot_token.get_secret_value(),
            default=DefaultBotProperties(
                parse_mode=ParseMode.HTML,
                link_preview_is_disabled=True,
            ),
        )
    except ImportError:
        # Для старых версий aiogram 3.2.0 используем параметры напрямую
        return Bot(
            token=config.telegram.bot_token.get_secret_value(),
            parse_mode=ParseMode.HTML,
        )
