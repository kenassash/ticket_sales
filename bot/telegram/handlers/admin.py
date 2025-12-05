from aiogram import Router
from aiogram.types import Message
from aiogram.filters import Command

from bot.telegram.filters import ChatTypeFilter, IsAdmin

admin = Router()
admin.message.filter(ChatTypeFilter(["private"]), IsAdmin())


