"""Telegram notification service for sending messages to users."""

import logging

from aiogram import Bot
from aiogram.enums.parse_mode import ParseMode
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.enums import UserRole
from app.db.models import Passenger, User

logger = logging.getLogger(__name__)


def create_bot_instance(bot_token: str) -> Bot:
    """Create bot instance for sending messages."""
    # В aiogram 3.2.0 DefaultBotProperties может отсутствовать
    # Используем параметры напрямую
    try:
        from aiogram.client.default import DefaultBotProperties
        return Bot(
            token=bot_token,
            default=DefaultBotProperties(
                parse_mode=ParseMode.HTML,
                link_preview_is_disabled=True,
            ),
        )
    except ImportError:
        # Для старых версий aiogram 3.2.0 используем параметры напрямую
        return Bot(
            token=bot_token,
            parse_mode=ParseMode.HTML,
        )


def format_passenger_message(passenger: Passenger, manager: User) -> str:
    """Format passenger information for notification message."""
    from pathlib import Path
    
    # Формируем ФИО
    full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
    full_name = " ".join(full_name_parts)
    
    # Формируем информацию о транспорте
    transport_info = ""
    if passenger.transport_type.value == "plane":
        transport_info = "✈️ <b>Самолёт</b>"
    elif passenger.transport_type.value == "train":
        transport_info = "🚂 <b>Поезд</b>"
    elif passenger.transport_type.value == "self_car":
        transport_info = "🚗 <b>Самостоятельно на машине</b>"
    elif passenger.transport_type.value == "self":
        transport_info = "🚶 <b>Самостоятельно</b>"
    
    # Формируем даты
    arrival_date_str = passenger.arrival_date.strftime("%d.%m.%Y")
    arrival_time_str = passenger.arrival_time.strftime("%H:%M")
    
    # Формируем дополнительные поля
    additional_info = []
    if passenger.phone_number:
        additional_info.append(f"📞 <b>Телефон:</b> {passenger.phone_number}")
    if passenger.people_count and passenger.people_count > 1:
        additional_info.append(f"👥 <b>Количество человек:</b> {passenger.people_count}")
    # Координатор скрыт для встречающих
    if passenger.destination:
        destination_str = passenger.destination.value
        if passenger.destination_detail:
            destination_str += f" ({passenger.destination_detail.value})"
        additional_info.append(f"📍 <b>Место назначения:</b> {destination_str}")
    
    # Проверяем наличие билетов
    ticket_status = ""
    if passenger.ticket_files and len(passenger.ticket_files) > 0:
        ticket_status = f"\n📄 Билетов прикреплено: {len(passenger.ticket_files)}"
    else:
        ticket_status = "\n⚠️ <b>ВНИМАНИЕ:</b> Билеты не прикреплены!"
    
    message_parts = [
        f"🆕 <b>Новый пассажир</b>\n",
        f"👤 <b>ФИО:</b> {full_name}",
        transport_info,
        f"📅 <b>Дата прибытия:</b> {arrival_date_str}",
        f"🕐 <b>Время прибытия:</b> {arrival_time_str}",
    ]
    
    # Добавляем дополнительные поля, если они есть
    if additional_info:
        message_parts.extend(additional_info)
    
    # Добавляем информацию о билете (менеджер скрыт для встречающих)
    message_parts.append(ticket_status)
    
    message = "\n".join(message_parts)
    
    return message


# ОТКЛЮЧЕНО: встречающие не получают уведомления о новых пассажирах
# async def notify_greeters_about_passenger(
#     passenger_id: int,
#     manager_telegram_id: int,
#     bot_token: str,
#     session_pool,
# ) -> None:
#     """Send notification to all greeters about new passenger."""
#     try:
#         # Создаем новую сессию для получения данных
#         async with session_pool() as session:
#             # Получаем пассажира
#             passenger_result = await session.execute(
#                 select(Passenger).where(Passenger.id == passenger_id)
#             )
#             passenger = passenger_result.scalar_one_or_none()
#             
#             if not passenger:
#                 logger.error(f"Passenger {passenger_id} not found")
#                 return
#             
#             # Получаем менеджера
#             manager_result = await session.execute(
#                 select(User).where(User.telegram_id == manager_telegram_id)
#             )
#             manager = manager_result.scalar_one_or_none()
#             
#             if not manager:
#                 logger.error(f"Manager {manager_telegram_id} not found")
#                 return
#             
#             # Получаем всех встречающих
#             greeters_result = await session.execute(
#                 select(User).where(User.role == UserRole.GREETER)
#             )
#             greeters = greeters_result.scalars().all()
#             
#             if not greeters:
#                 logger.info("No greeters found to notify")
#                 return
#         
#         # Создаем экземпляр бота
#         bot = create_bot_instance(bot_token)
#         
#         # Формируем сообщение
#         message = format_passenger_message(passenger, manager)
#         
#         # Отправляем сообщение всем встречающим
#         sent_count = 0
#         for greeter in greeters:
#             try:
#                 await bot.send_message(
#                     chat_id=greeter.telegram_id,
#                     text=message,
#                 )
#                 sent_count += 1
#                 logger.info(f"Notification sent to greeter {greeter.telegram_id}")
#             except Exception as e:
#                 logger.error(
#                     f"Failed to send notification to greeter {greeter.telegram_id}: {e}"
#                 )
#         
#         logger.info(f"Notifications sent to {sent_count}/{len(greeters)} greeters")
#         
#         # Закрываем сессию бота
#         await bot.session.close()
#         
#     except Exception as e:
#         logger.error(f"Error sending notifications to greeters: {e}", exc_info=True)


async def notify_greeters_about_passenger_update(
    passenger_id: int,
    bot_token: str,
    session_pool,
) -> None:
    """Send notification to all greeters about updated passenger (for near dates)."""
    try:
        async with session_pool() as session:
            passenger_result = await session.execute(
                select(Passenger).where(Passenger.id == passenger_id)
            )
            passenger = passenger_result.scalar_one_or_none()
            if not passenger:
                logger.error(f"Passenger {passenger_id} not found for update notification")
                return

            # Менеджер нужен для подписи
            manager = None
            if passenger.manager_id:
                manager_result = await session.execute(
                    select(User).where(User.id == passenger.manager_id)
                )
                manager = manager_result.scalar_one_or_none()

            greeters_result = await session.execute(
                select(User).where(User.role == UserRole.GREETER)
            )
            greeters = greeters_result.scalars().all()
            if not greeters:
                logger.info("No greeters found to notify about update")
                return

        bot = create_bot_instance(bot_token)

        # Формируем сообщение
        full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
        full_name = " ".join(full_name_parts)

        transport_info = ""
        if passenger.transport_type.value == "plane":
            transport_info = "✈️ Самолёт"
        elif passenger.transport_type.value == "train":
            transport_info = "🚂 Поезд"
        elif passenger.transport_type.value == "self_car":
            transport_info = "🚗 Самостоятельно на машине"
        elif passenger.transport_type.value == "self":
            transport_info = "🚶 Самостоятельно"

        arrival_date_str = passenger.arrival_date.strftime("%d.%m.%Y")
        arrival_time_str = passenger.arrival_time.strftime("%H:%M")

        message_parts = [
            "♻️ <b>Обновление пассажира</b>\n",
            f"👤 <b>ФИО:</b> {full_name}",
            transport_info,
            f"📅 <b>Дата прибытия:</b> {arrival_date_str}",
            f"🕐 <b>Время прибытия:</b> {arrival_time_str}",
            f"👥 <b>Количество человек:</b> {passenger.people_count}",
        ]
        if passenger.comment:
            message_parts.append(f"💬 <b>Комментарий:</b> {passenger.comment}")
        # Менеджер скрыт для встречающих

        message = "\n".join(message_parts)

        for greeter in greeters:
            try:
                await bot.send_message(
                    chat_id=greeter.telegram_id,
                    text=message,
                )
            except Exception as e:
                logger.error(f"Failed to send update to greeter {greeter.telegram_id}: {e}")

        await bot.session.close()
    except Exception as e:
        logger.error(f"Error sending update notifications to greeters: {e}", exc_info=True)


async def notify_managers_and_admins_about_new_passenger(
    passenger_id: int,
    bot_token: str,
    session_pool,
) -> None:
    """Send notification to all managers and admins about new passenger."""
    try:
        async with session_pool() as session:
            # Получаем пассажира с загрузкой менеджера
            passenger_result = await session.execute(
                select(Passenger)
                .options(selectinload(Passenger.manager))
                .where(Passenger.id == passenger_id)
            )
            passenger = passenger_result.scalar_one_or_none()
            
            if not passenger:
                logger.error(f"Passenger {passenger_id} not found")
                return
            
            # Получаем всех менеджеров и администраторов (исключая встречающих)
            users_result = await session.execute(
                select(User).where(
                    User.role.in_((UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER))
                )
            )
            recipients = users_result.scalars().all()
            
            if not recipients:
                logger.info("No managers or admins found to notify")
                return
        
        # Создаем экземпляр бота
        bot = create_bot_instance(bot_token)
        
        # Получаем упоминание менеджера, который добавил туриста
        manager_mention = ""
        if passenger.manager and passenger.manager.username:
            manager_mention = f"@{passenger.manager.username}"
        
        # Формируем сообщение
        full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
        full_name = " ".join(full_name_parts) if full_name_parts else "Не указано"
        
        transport_info = ""
        if passenger.transport_type.value == "plane":
            transport_info = "✈️ Самолёт"
        elif passenger.transport_type.value == "train":
            transport_info = "🚂 Поезд"
        elif passenger.transport_type.value == "self_car":
            transport_info = "🚗 Самостоятельно на машине"
        elif passenger.transport_type.value == "self":
            transport_info = "🚶 Самостоятельно"
        
        arrival_date_str = passenger.arrival_date.strftime("%d.%m.%Y")
        arrival_time_str = passenger.arrival_time.strftime("%H:%M")
        
        message_parts = [
            "🆕 <b>Новый турист</b>",
        ]
        
        # Добавляем упоминание менеджера, если есть
        if manager_mention:
            message_parts.append(f"Добавил: {manager_mention}")
        
        message_parts.extend([
            "",
            f"👤 <b>ФИО:</b> {full_name}",
            f"{transport_info}",
            f"📅 <b>Дата прибытия:</b> {arrival_date_str}",
            f"🕐 <b>Время прибытия:</b> {arrival_time_str}",
        ])
        
        if passenger.people_count:
            message_parts.append(f"👥 <b>Количество человек:</b> {passenger.people_count}")
        
        if passenger.phone_number:
            message_parts.append(f"📞 <b>Телефон:</b> {passenger.phone_number}")
        
        if passenger.destination:
            destination_str = passenger.destination.value
            if passenger.destination_detail:
                destination_str += f" ({passenger.destination_detail.value})"
            message_parts.append(f"📍 <b>Место назначения:</b> {destination_str}")
        
        if passenger.comment:
            message_parts.append(f"💬 <b>Комментарий:</b> {passenger.comment}")
        
        message = "\n".join(message_parts)
        
        # Отправляем сообщение всем менеджерам и администраторам
        sent_count = 0
        for recipient in recipients:
            try:
                await bot.send_message(
                    chat_id=recipient.telegram_id,
                    text=message,
                )
                sent_count += 1
            except Exception as e:
                logger.error(f"Failed to send notification to {recipient.role.value} {recipient.telegram_id}: {e}")
        
        logger.info(f"Notifications sent to {sent_count}/{len(recipients)} managers/admins")
        
        # Закрываем сессию бота
        await bot.session.close()
        
    except Exception as e:
        logger.error(f"Error sending notifications to managers/admins: {e}", exc_info=True)

