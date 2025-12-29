"""Inline keyboards for start command."""

from aiogram.types import InlineKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.enums import UserRole


def get_start_keyboard(web_app_url: str, user_role: UserRole, greeter_url: str | None = None, admin_url: str | None = None, manager_url: str | None = None) -> InlineKeyboardMarkup:
    """Get inline keyboard with Mini App button."""
    builder = InlineKeyboardBuilder()

    # Кнопка для менеджеров/админов (создание пассажиров). Для встречающих не показываем.
    if user_role in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER):
        builder.button(
            text="🚀 Открыть приложение",
            web_app=WebAppInfo(url=web_app_url),
        )
    
    # Кнопка для менеджеров (календарь пассажиров)
    if user_role in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER) and manager_url:
        builder.button(
            text="📅 Календарь пассажиров",
            web_app=WebAppInfo(url=manager_url),
        )
    
    # Кнопка для встречающих (список пассажиров)
    if user_role == UserRole.GREETER and greeter_url:
        builder.button(
            text="👥 Список пассажиров",
            web_app=WebAppInfo(url=greeter_url),
        )

    # Кнопка для админов (админ-панель)
    if user_role in (UserRole.ADMIN, UserRole.OWNER) and admin_url:
        builder.button(
            text="⚙️ Админ-панель",
            web_app=WebAppInfo(url=admin_url),
        )

    builder.adjust(1)
    return builder.as_markup()

