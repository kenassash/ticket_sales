from aiogram import Router, Bot

from bot.telegram.filters import ChatTypeFilter


driver_router = Router()
driver_router.message.filter(ChatTypeFilter(['private']))

