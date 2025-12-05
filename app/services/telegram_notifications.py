"""Telegram notification service for sending messages to users."""

import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums.parse_mode import ParseMode
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import UserRole
from app.db.models import Passenger, User

logger = logging.getLogger(__name__)


def create_bot_instance(bot_token: str) -> Bot:
    """Create bot instance for sending messages."""
    return Bot(
        token=bot_token,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview_is_disabled=True,
        ),
    )


def format_passenger_message(passenger: Passenger, manager: User) -> str:
    """Format passenger information for notification message."""
    from pathlib import Path
    
    # Формируем ФИО
    full_name_parts = [passenger.last_name, passenger.first_name]
    if passenger.patronymic:
        full_name_parts.append(passenger.patronymic)
    full_name = " ".join(full_name_parts)
    
    # Формируем информацию о транспорте
    transport_info = ""
    if passenger.transport_type.value == "plane":
        transport_info = f"✈️ Самолёт\nРейс: {passenger.flight_number}"
    elif passenger.transport_type.value == "train":
        transport_info = f"🚂 Поезд\nНомер: {passenger.train_number}\nВагон: {passenger.carriage_number}"
    
    # Формируем даты
    arrival_date_str = passenger.arrival_date.strftime("%d.%m.%Y")
    arrival_time_str = passenger.arrival_time.strftime("%H:%M")
    
    # Проверяем наличие и размер билета
    ticket_status = ""
    if passenger.ticket_url:
        ticket_path = Path("static/uploads") / passenger.ticket_url.replace("/static/uploads/", "")
        if ticket_path.exists():
            file_size = ticket_path.stat().st_size
            if file_size == 0:
                ticket_status = "\n⚠️ <b>ВНИМАНИЕ:</b> Билет не прикреплен или поврежден!"
            else:
                ticket_status = f"\n📄 Билет прикреплен ({file_size // 1024} КБ)"
        else:
            ticket_status = "\n⚠️ <b>ВНИМАНИЕ:</b> Файл билета не найден!"
    else:
        ticket_status = "\n⚠️ <b>ВНИМАНИЕ:</b> Билет не прикреплен!"
    
    message = (
        f"🆕 <b>Новый пассажир</b>\n\n"
        f"👤 <b>ФИО:</b> {full_name}\n"
        f"{transport_info}\n"
        f"📅 <b>Дата прибытия:</b> {arrival_date_str}\n"
        f"🕐 <b>Время прибытия:</b> {arrival_time_str}\n"
        f"👨‍💼 <b>Менеджер:</b> {manager.username or f'ID {manager.telegram_id}'}"
        f"{ticket_status}"
    )
    
    return message


async def notify_greeters_about_passenger(
    passenger_id: int,
    manager_telegram_id: int,
    bot_token: str,
    session_pool,
) -> None:
    """Send notification to all greeters about new passenger."""
    try:
        # Создаем новую сессию для получения данных
        async with session_pool() as session:
            # Получаем пассажира
            passenger_result = await session.execute(
                select(Passenger).where(Passenger.id == passenger_id)
            )
            passenger = passenger_result.scalar_one_or_none()
            
            if not passenger:
                logger.error(f"Passenger {passenger_id} not found")
                return
            
            # Получаем менеджера
            manager_result = await session.execute(
                select(User).where(User.telegram_id == manager_telegram_id)
            )
            manager = manager_result.scalar_one_or_none()
            
            if not manager:
                logger.error(f"Manager {manager_telegram_id} not found")
                return
            
            # Получаем всех встречающих
            greeters_result = await session.execute(
                select(User).where(User.role == UserRole.GREETER)
            )
            greeters = greeters_result.scalars().all()
            
            if not greeters:
                logger.info("No greeters found to notify")
                return
        
        # Создаем экземпляр бота
        bot = create_bot_instance(bot_token)
        
        # Формируем сообщение
        message = format_passenger_message(passenger, manager)
        
        # Отправляем сообщение всем встречающим
        sent_count = 0
        for greeter in greeters:
            try:
                await bot.send_message(
                    chat_id=greeter.telegram_id,
                    text=message,
                )
                sent_count += 1
                logger.info(f"Notification sent to greeter {greeter.telegram_id}")
            except Exception as e:
                logger.error(
                    f"Failed to send notification to greeter {greeter.telegram_id}: {e}"
                )
        
        logger.info(f"Notifications sent to {sent_count}/{len(greeters)} greeters")
        
        # Закрываем сессию бота
        await bot.session.close()
        
    except Exception as e:
        logger.error(f"Error sending notifications to greeters: {e}", exc_info=True)

