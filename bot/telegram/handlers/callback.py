from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from sqlalchemy import select

from bot.telegram.filters import ChatTypeFilter
from app.db.session import SessionPool
from app.db.config.env import AppConfig

from app.db.config.env.telegram import TelegramConfig





router = Router()
router.callback_query.filter(ChatTypeFilter(['private']))

