from aiogram import Bot, types
from aiogram.types import Message
from aiogram.filters import Filter
from app.db.config.env import AppConfig


class IsAdmin(Filter):
    def __init__(self) -> None:
        pass

    async def __call__(self, message: types.Message, config: AppConfig) -> bool:
        return bool(message.from_user and message.from_user.id == config.telegram.admin_user_id)
