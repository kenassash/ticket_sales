from aiogram import Router, F, Bot

from bot.telegram.filters import ChatTypeFilter

user_group_router = Router()
user_group_router.message.filter(ChatTypeFilter(['group', 'supergroup']))
