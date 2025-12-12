"""Service for scheduling passenger arrival reminders."""

import logging
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.enums import UserRole
from app.db.models import Passenger, User
from app.db.session import SessionPool
from app.services.telegram_notifications import create_bot_instance

logger = logging.getLogger(__name__)

# Глобальный планировщик
scheduler: Optional[AsyncIOScheduler] = None


def get_scheduler() -> AsyncIOScheduler:
    """Get or create global scheduler instance."""
    global scheduler
    if scheduler is None:
        scheduler = AsyncIOScheduler()
        scheduler.start()
        logger.info("Reminder scheduler started")
    return scheduler


async def send_reminder_notification(
    passenger_id: int,
    reminder_type: str,  # "3_days", "1_day", "1_hour"
    bot_token: str,
    session_pool: SessionPool,
) -> None:
    """Send reminder notification to all greeters about upcoming passenger arrival."""
    try:
        async with session_pool() as session:
            # Получаем пассажира
            passenger = await session.scalar(
                select(Passenger)
                .options(
                    selectinload(Passenger.manager),
                )
                .where(Passenger.id == passenger_id)
            )
            
            if not passenger:
                logger.warning(f"Passenger {passenger_id} not found for reminder")
                return
            
            # Проверяем, не встречен ли уже пассажир
            if passenger.is_met:
                logger.info(f"Passenger {passenger_id} already met, skipping reminder")
                return
            
            # Проверяем, не было ли уже отправлено это напоминание
            if reminder_type == "3_days" and passenger.reminder_3_days_sent:
                logger.info(f"3-day reminder already sent for passenger {passenger_id}, skipping")
                return
            elif reminder_type == "1_day" and passenger.reminder_1_day_sent:
                logger.info(f"1-day reminder already sent for passenger {passenger_id}, skipping")
                return
            elif reminder_type == "1_hour" and passenger.reminder_1_hour_sent:
                logger.info(f"1-hour reminder already sent for passenger {passenger_id}, skipping")
                return
            
            # Получаем всех встречающих
            result = await session.execute(
                select(User).where(User.role == UserRole.GREETER)
            )
            greeters = result.scalars().all()
            
            if not greeters:
                logger.info("No greeters found to notify")
                return
        
        # Создаем экземпляр бота
        bot = create_bot_instance(bot_token)
        
        # Формируем сообщение с напоминанием
        full_name_parts = [passenger.last_name, passenger.first_name]
        if passenger.patronymic:
            full_name_parts.append(passenger.patronymic)
        full_name = " ".join(full_name_parts)
        
        transport_info = ""
        if passenger.transport_type.value == "plane":
            transport_info = "✈️ <b>Самолёт</b>"
        elif passenger.transport_type.value == "train":
            transport_info = "🚂 <b>Поезд</b>"
        elif passenger.transport_type.value == "self_car":
            transport_info = "🚗 <b>Самостоятельно на машине</b>"
        elif passenger.transport_type.value == "self":
            transport_info = "🚶 <b>Самостоятельно</b>"
        
        arrival_date_str = passenger.arrival_date.strftime("%d.%m.%Y")
        arrival_time_str = passenger.arrival_time.strftime("%H:%M")
        
        # Определяем текст напоминания в зависимости от типа
        reminder_text = ""
        if reminder_type == "3_days":
            reminder_text = "⏰ <b>Напоминание: до прибытия 3 суток</b>"
        elif reminder_type == "1_day":
            reminder_text = "⏰ <b>Напоминание: до прибытия 1 сутки</b>"
        elif reminder_type == "1_hour":
            reminder_text = "⏰ <b>Напоминание: до прибытия 1 час</b>"
        
        # Формируем дополнительные поля
        additional_info = []
        if passenger.phone_number:
            additional_info.append(f"📞 <b>Телефон:</b> {passenger.phone_number}")
        if passenger.people_count and passenger.people_count > 1:
            additional_info.append(f"👥 <b>Количество человек:</b> {passenger.people_count}")
        if passenger.coordinator:
            additional_info.append(f"👨‍💼 <b>Координатор:</b> {passenger.coordinator.value}")
        if passenger.destination:
            destination_str = passenger.destination.value
            if passenger.destination_detail:
                destination_str += f" ({passenger.destination_detail.value})"
            additional_info.append(f"📍 <b>Место назначения:</b> {destination_str}")
        
        message_parts = [
            f"{reminder_text}\n",
            f"👤 <b>ФИО:</b> {full_name}",
            transport_info,
            f"📅 <b>Дата прибытия:</b> {arrival_date_str}",
            f"🕐 <b>Время прибытия:</b> {arrival_time_str}",
        ]
        
        # Добавляем дополнительные поля, если они есть
        if additional_info:
            message_parts.extend(additional_info)
        
        # Менеджер скрыт для встречающих
        
        message = "\n".join(message_parts)
        
        # Отправляем сообщение всем встречающим
        sent_count = 0
        for greeter in greeters:
            try:
                await bot.send_message(
                    chat_id=greeter.telegram_id,
                    text=message,
                )
                sent_count += 1
                logger.info(f"Reminder sent to greeter {greeter.telegram_id} for passenger {passenger_id}")
            except Exception as e:
                logger.error(
                    f"Failed to send reminder to greeter {greeter.telegram_id}: {e}"
                )
        
        logger.info(f"Reminders sent to {sent_count}/{len(greeters)} greeters for passenger {passenger_id}")
        
        # Отмечаем напоминание как отправленное в БД
        async with session_pool() as session:
            passenger = await session.scalar(
                select(Passenger).where(Passenger.id == passenger_id)
            )
            if passenger:
                if reminder_type == "3_days":
                    passenger.reminder_3_days_sent = True
                elif reminder_type == "1_day":
                    passenger.reminder_1_day_sent = True
                elif reminder_type == "1_hour":
                    passenger.reminder_1_hour_sent = True
                await session.commit()
                logger.info(f"Marked {reminder_type} reminder as sent for passenger {passenger_id}")
        
        # Закрываем сессию бота
        await bot.session.close()
        
    except Exception as e:
        logger.error(f"Error sending reminder notification: {e}", exc_info=True)


async def check_and_schedule_reminders(
    passenger_id: int,
    arrival_date: datetime.date,
    arrival_time: datetime.time,
    bot_token: str,
    session_pool: SessionPool,
) -> None:
    """Check if reminders need to be scheduled and schedule them."""
    async with session_pool() as session:
        passenger = await session.scalar(
            select(Passenger).where(Passenger.id == passenger_id)
        )
        if not passenger:
            return
        
        # Проверяем, какие напоминания уже отправлены
        need_3_days = not passenger.reminder_3_days_sent
        need_1_day = not passenger.reminder_1_day_sent
        need_1_hour = not passenger.reminder_1_hour_sent
        
        if not (need_3_days or need_1_day or need_1_hour):
            logger.info(f"All reminders already sent for passenger {passenger_id}, skipping")
            return
    
    # Планируем только те напоминания, которые еще не отправлены
    schedule_passenger_reminders(
        passenger_id=passenger_id,
        arrival_date=arrival_date,
        arrival_time=arrival_time,
        bot_token=bot_token,
        session_pool=session_pool,
        skip_3_days=not need_3_days,
        skip_1_day=not need_1_day,
        skip_1_hour=not need_1_hour,
    )


def schedule_passenger_reminders(
    passenger_id: int,
    arrival_date: datetime.date,
    arrival_time: datetime.time,
    bot_token: str,
    session_pool: SessionPool,
    skip_3_days: bool = False,
    skip_1_day: bool = False,
    skip_1_hour: bool = False,
) -> None:
    """Schedule reminder notifications for a passenger."""
    scheduler = get_scheduler()
    
    # Вычисляем дату и время прибытия
    arrival_datetime = datetime.combine(arrival_date, arrival_time)
    
    # Вычисляем время для напоминаний
    reminder_3_days = arrival_datetime - timedelta(days=3)
    reminder_1_day = arrival_datetime - timedelta(days=1)
    reminder_1_hour = arrival_datetime - timedelta(hours=1)
    
    # Планируем напоминания только если они в будущем
    now = datetime.now()
    
    logger.info(
        f"Passenger {passenger_id}: arrival={arrival_datetime}, now={now}\n"
        f"  - 3-day reminder: {reminder_3_days} (in future: {reminder_3_days > now}, skip: {skip_3_days})\n"
        f"  - 1-day reminder: {reminder_1_day} (in future: {reminder_1_day > now}, skip: {skip_1_day})\n"
        f"  - 1-hour reminder: {reminder_1_hour} (in future: {reminder_1_hour > now}, skip: {skip_1_hour})"
    )
    
    scheduled_count = 0
    
    if not skip_3_days and reminder_3_days > now:
        scheduler.add_job(
            send_reminder_notification,
            trigger=DateTrigger(run_date=reminder_3_days),
            args=[passenger_id, "3_days", bot_token, session_pool],
            id=f"reminder_3d_{passenger_id}",
            replace_existing=True,
        )
        logger.info(f"✅ Scheduled 3-day reminder for passenger {passenger_id} at {reminder_3_days}")
        scheduled_count += 1
    elif skip_3_days:
        logger.debug(f"⏭️ Skipped 3-day reminder for passenger {passenger_id} (already sent)")
    else:
        logger.debug(f"⏭️ Skipped 3-day reminder for passenger {passenger_id} (time in past: {reminder_3_days})")
    
    if not skip_1_day and reminder_1_day > now:
        scheduler.add_job(
            send_reminder_notification,
            trigger=DateTrigger(run_date=reminder_1_day),
            args=[passenger_id, "1_day", bot_token, session_pool],
            id=f"reminder_1d_{passenger_id}",
            replace_existing=True,
        )
        logger.info(f"✅ Scheduled 1-day reminder for passenger {passenger_id} at {reminder_1_day}")
        scheduled_count += 1
    elif skip_1_day:
        logger.debug(f"⏭️ Skipped 1-day reminder for passenger {passenger_id} (already sent)")
    else:
        logger.debug(f"⏭️ Skipped 1-day reminder for passenger {passenger_id} (time in past: {reminder_1_day})")
    
    if not skip_1_hour and reminder_1_hour > now:
        scheduler.add_job(
            send_reminder_notification,
            trigger=DateTrigger(run_date=reminder_1_hour),
            args=[passenger_id, "1_hour", bot_token, session_pool],
            id=f"reminder_1h_{passenger_id}",
            replace_existing=True,
        )
        logger.info(f"✅ Scheduled 1-hour reminder for passenger {passenger_id} at {reminder_1_hour}")
        scheduled_count += 1
    elif skip_1_hour:
        logger.debug(f"⏭️ Skipped 1-hour reminder for passenger {passenger_id} (already sent)")
    else:
        logger.debug(f"⏭️ Skipped 1-hour reminder for passenger {passenger_id} (time in past: {reminder_1_hour})")
    
    logger.info(f"📅 Total reminders scheduled for passenger {passenger_id}: {scheduled_count}/3")


def cancel_passenger_reminders(passenger_id: int) -> None:
    """Cancel all scheduled reminders for a passenger."""
    scheduler = get_scheduler()
    
    job_ids = [
        f"reminder_3d_{passenger_id}",
        f"reminder_1d_{passenger_id}",
        f"reminder_1h_{passenger_id}",
    ]
    
    for job_id in job_ids:
        try:
            scheduler.remove_job(job_id)
            logger.info(f"Removed reminder job {job_id}")
        except Exception as e:
            logger.debug(f"Job {job_id} not found or already removed: {e}")


async def check_upcoming_passengers(
    bot_token: str,
    session_pool: SessionPool,
) -> None:
    """Periodically check for passengers with upcoming arrivals and schedule reminders if needed.
    
    This function runs every 15 minutes and checks for passengers with arrivals in the next 3 days.
    Only checks passengers who have at least one unsent reminder to reduce DB load.
    If reminders are not scheduled or need to be rescheduled (e.g., after DB changes),
    they will be automatically scheduled.
    """
    try:
        from app.services.reminder_scheduler import check_and_schedule_reminders
        from datetime import date
        
        async with session_pool() as session:
            # Получаем не встреченных пассажиров с прибытием в ближайшие 3 дня
            # И у которых хотя бы одно напоминание еще не отправлено
            # (это оптимизирует запрос - не проверяем тех, кому уже все напоминания отправлены)
            future_date = date.today() + timedelta(days=3)
            
            result = await session.execute(
                select(Passenger)
                .where(
                    Passenger.is_met == False,  # noqa: E712
                    Passenger.arrival_date <= future_date,
                    Passenger.arrival_date >= date.today(),  # Только будущие даты
                    # Хотя бы одно напоминание еще не отправлено
                    or_(
                        Passenger.reminder_3_days_sent == False,  # noqa: E712
                        Passenger.reminder_1_day_sent == False,  # noqa: E712
                        Passenger.reminder_1_hour_sent == False,  # noqa: E712
                    )
                )
            )
            passengers = result.scalars().all()
            
            if passengers:
                logger.debug(f"Periodic check: found {len(passengers)} passengers with upcoming arrivals and unsent reminders")
            
            for passenger in passengers:
                try:
                    # Проверяем, нужно ли планировать напоминания
                    # Эта функция автоматически отменяет старые и планирует новые, если нужно
                    await check_and_schedule_reminders(
                        passenger_id=passenger.id,
                        arrival_date=passenger.arrival_date,
                        arrival_time=passenger.arrival_time,
                        bot_token=bot_token,
                        session_pool=session_pool,
                    )
                except Exception as e:
                    logger.error(f"Failed to check reminders for passenger {passenger.id}: {e}")
    except Exception as e:
        logger.error(f"Error in periodic reminder check: {e}", exc_info=True)

