from aiogram import Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.telegram.filters import ChatTypeFilter
from bot.telegram.filters import IsAdmin
from app.db.config.env import AppConfig
from app.db.session import SessionPool
from app.db.models import User
from app.db.config.env.telegram import TelegramConfig
try:
    # Legacy fallback if TELEGRAM_WEB_APP_URL is not provided in pydantic config
    from config import WEB_APP_URL as LEGACY_WEB_APP_URL  # type: ignore
except Exception:  # pragma: no cover
    LEGACY_WEB_APP_URL = ""


router = Router()
router.message.filter(ChatTypeFilter(['private']))


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    config: AppConfig,
    session_pool: SessionPool,
    state: FSMContext,
) -> None:
    """Handle /start command with Mini App button."""
    # Очищаем состояние FSM
    await state.clear()
    
    tg = message.from_user
    telegram_id = tg.id
    username = tg.username or "user"
    
    # Получаем или создаём пользователя
    async with session_pool() as session:  # type: AsyncSession
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalars().first()
        
        if user is None:
            # Создаём нового пользователя с ролью GUEST по умолчанию
            from app.db.enums import UserRole
            user = User(
                telegram_id=telegram_id,
                username=username,
                role=UserRole.GUEST,  # По умолчанию гость
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
    
    # Получаем URL для Mini App
    web_app_url = (
        config.telegram.web_app_url
        or LEGACY_WEB_APP_URL
    )
    
    # Если URL не задан, используем дефолтный
    if not web_app_url:
        try:
            from config import WEB_APP_URL, WEB_APP_PORT
            if WEB_APP_URL:
                web_app_url = WEB_APP_URL
            else:
                web_app_url = f"http://127.0.0.1:{WEB_APP_PORT}"
        except Exception:
            web_app_url = "http://127.0.0.1:8080"
    
    if not web_app_url:
        await message.answer(
            "⚠️ Mini App не настроен. Обратитесь к администратору."
        )
        return
    
    # Импортируем клавиатуру
    from bot.telegram.keyboards.inline.start import get_start_keyboard
    
    # Формируем URL для страниц встречающих, менеджеров и админ-панели
    greeter_url = None
    admin_url = None
    manager_url = None
    if web_app_url:
        # Убираем trailing slash если есть
        base_url = web_app_url.rstrip("/")
        greeter_url = f"{base_url}/greeter"
        admin_url = f"{base_url}/admin"
        manager_url = f"{base_url}/manager"
    
    # Определяем роль пользователя для приветствия
    role_names = {
        "guest": "Гость",
        "manager": "Менеджер",
        "senior_manager": "Старший менеджер",
        "greeter": "Встречающий",
        "admin": "Администратор",
        "owner": "Владелец",
    }
    role_name = role_names.get(user.role.value, "Пользователь")
    
    # Для гостей - только сообщение без кнопок
    if user.role.value == "guest":
        greeting = (
            f"👋 Добро пожаловать, {username}!\n\n"
            f"Ваша роль: <b>{role_name}</b>\n\n"
            f"Ожидайте назначения роли администратором."
        )
        await message.answer(greeting)
        return
    
    # Формируем приветствие в зависимости от роли
    # Примечание: кнопки контролируются отдельно в get_start_keyboard()
    # Это условие влияет только на текст приветствия
    if user.role.value in ("greeter", "admin", "owner"):
        greeting = (
            f"👋 Добро пожаловать, {username}!\n\n"
            f"Ваша роль: <b>{role_name}</b>\n\n"
            f"Выберите действие:"
        )
    else:
        greeting = (
            f"👋 Добро пожаловать, {username}!\n\n"
            f"Ваша роль: <b>{role_name}</b>\n\n"
            f"Нажмите кнопку ниже, чтобы открыть приложение:"
        )
    
    await message.answer(
        greeting,
        reply_markup=get_start_keyboard(web_app_url, user.role, greeter_url, admin_url, manager_url),
    )


