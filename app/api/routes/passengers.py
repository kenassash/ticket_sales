"""Passengers API routes."""

import logging
from datetime import date, time
from pathlib import Path
from time import time as unix_time
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_async_session
from app.db.enums import TransportType, UserRole
from app.db.models import Passenger, User
from app.db.session import SessionPool
from app.schemas.passenger import PassengerCreate, PassengerUpdate
from app.services.telegram_notifications import notify_greeters_about_passenger

logger = logging.getLogger(__name__)

UPLOAD_DIR = Path("static/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

router = APIRouter(prefix="/api/passengers", tags=["passengers"])


async def _save_ticket_file(upload: UploadFile) -> str:
    """Save uploaded ticket file and return relative URL."""
    # Получаем расширение из оригинального имени или из content-type
    original_filename = upload.filename or "ticket"
    extension = Path(original_filename).suffix
    if not extension:
        # Пробуем определить по content-type
        content_type = upload.content_type or ""
        if "jpeg" in content_type or "jpg" in content_type:
            extension = ".jpg"
        elif "png" in content_type:
            extension = ".png"
        else:
            extension = ".jpg"  # По умолчанию
    
    # Очищаем имя файла от недопустимых символов
    safe_filename = "".join(c for c in original_filename if c.isalnum() or c in "._-")[:50]
    if not safe_filename or safe_filename == "":
        safe_filename = "ticket"
    
    filename = f"ticket_{int(unix_time())}_{safe_filename}{extension}".replace(" ", "_")
    file_path = UPLOAD_DIR / filename
    
    # Читаем и сохраняем файл
    content = await upload.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Загруженный файл пустой. Пожалуйста, прикрепите билет.")
    
    file_path.write_bytes(content)
    
    # Проверяем, что файл сохранился
    if not file_path.exists():
        raise HTTPException(status_code=500, detail="Не удалось сохранить файл билета")
    
    file_size = file_path.stat().st_size
    if file_size == 0:
        # Удаляем пустой файл
        file_path.unlink()
        raise HTTPException(status_code=400, detail="Файл билета пустой. Пожалуйста, прикрепите корректный билет.")
    
    logger.info(f"Ticket file saved: {filename}, size: {file_size} bytes")
    return f"/static/uploads/{filename}"


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_passenger(
    background_tasks: BackgroundTasks,
    last_name: str = Form(...),
    first_name: str = Form(...),
    patronymic: Optional[str] = Form(None),
    transport_type: TransportType = Form(...),
    departure_date: date = Form(...),
    arrival_date: date = Form(...),
    arrival_time: time = Form(...),
    flight_number: Optional[str] = Form(None),
    train_number: Optional[str] = Form(None),
    carriage_number: Optional[str] = Form(None),
    manager_telegram_id: int = Form(...),
    greeter_telegram_id: Optional[int] = Form(None),
    ticket_file: UploadFile = File(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, int]:
    """Create passenger from Mini App form."""
    payload = PassengerCreate(
        last_name=last_name,
        first_name=first_name,
        patronymic=patronymic,
        transport_type=transport_type,
        departure_date=departure_date,
        arrival_date=arrival_date,
        arrival_time=arrival_time,
        flight_number=flight_number,
        train_number=train_number,
        carriage_number=carriage_number,
        manager_telegram_id=manager_telegram_id,
        greeter_telegram_id=greeter_telegram_id,
    )

    manager = await session.scalar(
        select(User).where(User.telegram_id == payload.manager_telegram_id)
    )
    if manager is None:
        raise HTTPException(status_code=404, detail="Manager not found")

    greeter = None
    if payload.greeter_telegram_id:
        greeter = await session.scalar(
            select(User).where(User.telegram_id == payload.greeter_telegram_id)
        )
        if greeter is None:
            raise HTTPException(status_code=404, detail="Greeter not found")

    if payload.transport_type == TransportType.PLANE:
        if not payload.flight_number:
            raise HTTPException(
                status_code=400,
                detail="Flight number is required for plane passengers",
            )
    elif payload.transport_type == TransportType.TRAIN:
        if not payload.train_number or not payload.carriage_number:
            raise HTTPException(
                status_code=400,
                detail="Train and carriage numbers are required for train passengers",
            )

    ticket_url = await _save_ticket_file(ticket_file)

    passenger = Passenger(
        last_name=payload.last_name,
        first_name=payload.first_name,
        patronymic=payload.patronymic,
        transport_type=payload.transport_type,
        departure_date=payload.departure_date,
        arrival_date=payload.arrival_date,
        arrival_time=payload.arrival_time,
        flight_number=payload.flight_number,
        train_number=payload.train_number,
        carriage_number=payload.carriage_number,
        ticket_url=ticket_url,
        manager_id=manager.id,
        greeter_id=greeter.id if greeter else None,
    )

    session.add(passenger)
    await session.commit()
    await session.refresh(passenger)

    # Отправляем уведомления всем встречающим в фоне
    try:
        # Получаем токен бота из конфигурации
        from app.db.config.env.telegram import TelegramConfig
        from app.api.deps import _session_pool
        from app.services.reminder_scheduler import schedule_passenger_reminders
        
        telegram_config = TelegramConfig()
        bot_token = telegram_config.bot_token.get_secret_value()
        
        # Добавляем задачу в фон (не блокируем ответ)
        background_tasks.add_task(
            notify_greeters_about_passenger,
            passenger_id=passenger.id,
            manager_telegram_id=manager.telegram_id,
            bot_token=bot_token,
            session_pool=_session_pool,
        )
        
        # Планируем автоматические напоминания
        from app.services.reminder_scheduler import check_and_schedule_reminders
        # Используем background task для асинхронной проверки и планирования
        background_tasks.add_task(
            check_and_schedule_reminders,
            passenger_id=passenger.id,
            arrival_date=passenger.arrival_date,
            arrival_time=passenger.arrival_time,
            bot_token=bot_token,
            session_pool=_session_pool,
        )
    except Exception as e:
        # Логируем ошибку, но не прерываем создание пассажира
        logger.error(f"Failed to schedule notifications to greeters: {e}", exc_info=True)

    return {"id": passenger.id}


@router.get("/for-manager")
async def get_passengers_for_manager(
    telegram_id: int,
    session: AsyncSession = Depends(get_async_session),
) -> list[dict]:
    """Get list of all passengers for manager (manager, admin, owner only)."""
    # Проверяем, что пользователь существует
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.role not in (UserRole.MANAGER, UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(
            status_code=403,
            detail="Only managers, admins and owners can access this endpoint"
        )
    
    # Получаем всех пассажиров, отсортированных по дате прибытия
    result = await session.execute(
        select(Passenger)
        .options(
            selectinload(Passenger.manager),
            selectinload(Passenger.greeter),
        )
        .order_by(Passenger.arrival_date, Passenger.arrival_time)
    )
    passengers = result.scalars().all()
    
    # Формируем ответ
    passengers_data = []
    for passenger in passengers:
        # Формируем ФИО
        full_name_parts = [passenger.last_name, passenger.first_name]
        if passenger.patronymic:
            full_name_parts.append(passenger.patronymic)
        full_name = " ".join(full_name_parts)
        
        # Формируем информацию о транспорте
        transport_info = {}
        if passenger.transport_type == TransportType.PLANE:
            transport_info = {
                "type": "plane",
                "flight_number": passenger.flight_number,
            }
        elif passenger.transport_type == TransportType.TRAIN:
            transport_info = {
                "type": "train",
                "train_number": passenger.train_number,
                "carriage_number": passenger.carriage_number,
            }
        
        passengers_data.append({
            "id": passenger.id,
            "full_name": full_name,
            "last_name": passenger.last_name,
            "first_name": passenger.first_name,
            "patronymic": passenger.patronymic,
            "transport": transport_info,
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "ticket_url": passenger.ticket_url,
            "is_met": passenger.is_met,
            "met_at": passenger.met_at.isoformat() if passenger.met_at else None,
            "manager_username": passenger.manager.username if passenger.manager else None,
            "greeter_username": passenger.greeter.username if passenger.greeter else None,
            "created_at": passenger.created_at.isoformat(),
        })
    
    return passengers_data


@router.get("/for-greeter")
async def get_passengers_for_greeter(
    telegram_id: int,
    session: AsyncSession = Depends(get_async_session),
) -> list[dict]:
    """Get list of passengers that haven't been met yet for greeter."""
    # Проверяем, что пользователь существует и является встречающим
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.role != UserRole.GREETER:
        raise HTTPException(
            status_code=403,
            detail="Only greeters can access this endpoint"
        )
    
    # Получаем всех не встреченных пассажиров, отсортированных по дате прибытия
    result = await session.execute(
        select(Passenger)
        .where(Passenger.is_met == False)  # noqa: E712
        .order_by(Passenger.arrival_date, Passenger.arrival_time)
    )
    passengers = result.scalars().all()
    
    # Формируем ответ
    passengers_data = []
    for passenger in passengers:
        # Формируем ФИО
        full_name_parts = [passenger.last_name, passenger.first_name]
        if passenger.patronymic:
            full_name_parts.append(passenger.patronymic)
        full_name = " ".join(full_name_parts)
        
        # Формируем информацию о транспорте
        transport_info = {}
        if passenger.transport_type == TransportType.PLANE:
            transport_info = {
                "type": "plane",
                "flight_number": passenger.flight_number,
            }
        elif passenger.transport_type == TransportType.TRAIN:
            transport_info = {
                "type": "train",
                "train_number": passenger.train_number,
                "carriage_number": passenger.carriage_number,
            }
        
        passengers_data.append({
            "id": passenger.id,
            "full_name": full_name,
            "last_name": passenger.last_name,
            "first_name": passenger.first_name,
            "patronymic": passenger.patronymic,
            "transport": transport_info,
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "ticket_url": passenger.ticket_url,
            "manager_username": passenger.manager.username if passenger.manager else None,
            "created_at": passenger.created_at.isoformat(),
        })
    
    return passengers_data


@router.get("/{passenger_id}")
async def get_passenger(
    passenger_id: int,
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Get passenger by ID (manager, admin, owner only)."""
    # Проверяем, что пользователь существует
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Проверяем права доступа
    if user.role not in (UserRole.MANAGER, UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(
            status_code=403,
            detail="Access denied. Manager, Admin or Owner role required."
        )
    
    # Получаем пассажира
    passenger = await session.scalar(
        select(Passenger)
        .options(
            selectinload(Passenger.manager),
            selectinload(Passenger.greeter),
        )
        .where(Passenger.id == passenger_id)
    )
    if passenger is None:
        raise HTTPException(status_code=404, detail="Passenger not found")
    
    # Формируем ФИО
    full_name_parts = [passenger.last_name, passenger.first_name]
    if passenger.patronymic:
        full_name_parts.append(passenger.patronymic)
    full_name = " ".join(full_name_parts)
    
    # Формируем информацию о транспорте
    transport_info = {}
    if passenger.transport_type == TransportType.PLANE:
        transport_info = {
            "type": "plane",
            "flight_number": passenger.flight_number,
        }
    elif passenger.transport_type == TransportType.TRAIN:
        transport_info = {
            "type": "train",
            "train_number": passenger.train_number,
            "carriage_number": passenger.carriage_number,
        }
    
    return {
        "id": passenger.id,
        "full_name": full_name,
        "last_name": passenger.last_name,
        "first_name": passenger.first_name,
        "patronymic": passenger.patronymic,
        "transport_type": passenger.transport_type.value,
        "transport": transport_info,
        "departure_date": passenger.departure_date.isoformat(),
        "arrival_date": passenger.arrival_date.isoformat(),
        "arrival_time": passenger.arrival_time.strftime("%H:%M"),
        "flight_number": passenger.flight_number,
        "train_number": passenger.train_number,
        "carriage_number": passenger.carriage_number,
        "ticket_url": passenger.ticket_url,
        "is_met": passenger.is_met,
        "met_at": passenger.met_at.isoformat() if passenger.met_at else None,
        "manager_id": passenger.manager_id,
        "manager_username": passenger.manager.username if passenger.manager else None,
        "greeter_id": passenger.greeter_id,
        "greeter_username": passenger.greeter.username if passenger.greeter else None,
        "created_at": passenger.created_at.isoformat(),
    }


@router.patch("/{passenger_id}")
async def update_passenger(
    passenger_id: int,
    background_tasks: BackgroundTasks,
    telegram_id: int = Query(...),
    last_name: Optional[str] = Form(None),
    first_name: Optional[str] = Form(None),
    patronymic: Optional[str] = Form(None),
    transport_type: Optional[TransportType] = Form(None),
    departure_date: Optional[date] = Form(None),
    arrival_date: Optional[date] = Form(None),
    arrival_time: Optional[time] = Form(None),
    flight_number: Optional[str] = Form(None),
    train_number: Optional[str] = Form(None),
    carriage_number: Optional[str] = Form(None),
    is_met: Optional[bool] = Form(None),
    ticket_file: Optional[UploadFile] = File(None),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Update passenger data (manager, admin, owner only)."""
    # Проверяем, что пользователь существует
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Проверяем права доступа
    if user.role not in (UserRole.MANAGER, UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(
            status_code=403,
            detail="Access denied. Manager, Admin or Owner role required."
        )
    
    # Получаем пассажира
    passenger = await session.scalar(
        select(Passenger).where(Passenger.id == passenger_id)
    )
    if passenger is None:
        raise HTTPException(status_code=404, detail="Passenger not found")
    
    # Сохраняем старые значения для проверки изменений
    old_arrival_date = passenger.arrival_date
    old_arrival_time = passenger.arrival_time
    old_is_met = passenger.is_met
    
    # Обновляем поля, если они переданы
    if last_name is not None:
        passenger.last_name = last_name
    if first_name is not None:
        passenger.first_name = first_name
    if patronymic is not None:
        passenger.patronymic = patronymic if patronymic.strip() else None
    
    if transport_type is not None:
        passenger.transport_type = transport_type
    
    if departure_date is not None:
        passenger.departure_date = departure_date
    if arrival_date is not None:
        passenger.arrival_date = arrival_date
    if arrival_time is not None:
        passenger.arrival_time = arrival_time
    
    # Обновляем данные транспорта в зависимости от типа
    if transport_type is not None:
        if transport_type == TransportType.PLANE:
            if flight_number is not None:
                passenger.flight_number = flight_number
            passenger.train_number = None
            passenger.carriage_number = None
        elif transport_type == TransportType.TRAIN:
            if train_number is not None:
                passenger.train_number = train_number
            if carriage_number is not None:
                passenger.carriage_number = carriage_number
            passenger.flight_number = None
    else:
        # Если тип транспорта не меняется, обновляем только переданные поля
        if flight_number is not None:
            passenger.flight_number = flight_number
        if train_number is not None:
            passenger.train_number = train_number
        if carriage_number is not None:
            passenger.carriage_number = carriage_number
    
    # Обновляем статус встречи
    if is_met is not None:
        from datetime import datetime
        passenger.is_met = is_met
        if is_met and not passenger.met_at:
            passenger.met_at = datetime.now()
        elif not is_met:
            passenger.met_at = None
            passenger.greeter_id = None
    
    # Обновляем билет, если передан новый файл
    if ticket_file is not None:
        ticket_url = await _save_ticket_file(ticket_file)
        passenger.ticket_url = ticket_url
    
    # Валидация данных транспорта
    if passenger.transport_type == TransportType.PLANE:
        if not passenger.flight_number:
            raise HTTPException(
                status_code=400,
                detail="Flight number is required for plane transport"
            )
    elif passenger.transport_type == TransportType.TRAIN:
        if not passenger.train_number:
            raise HTTPException(
                status_code=400,
                detail="Train number is required for train transport"
            )
        if not passenger.carriage_number:
            raise HTTPException(
                status_code=400,
                detail="Carriage number is required for train transport"
            )
    
    await session.commit()
    await session.refresh(passenger)
    
    # Если изменились дата или время прибытия, или статус is_met, перепланируем напоминания
    if (passenger.arrival_date != old_arrival_date or 
        passenger.arrival_time != old_arrival_time or
        passenger.is_met != old_is_met):
        try:
            from app.db.config.env.telegram import TelegramConfig
            from app.api.deps import _session_pool
            from app.services.reminder_scheduler import cancel_passenger_reminders, check_and_schedule_reminders
            
            telegram_config = TelegramConfig()
            bot_token = telegram_config.bot_token.get_secret_value()
            
            # Отменяем старые напоминания
            cancel_passenger_reminders(passenger.id)
            
            # Если пассажир не встречен, планируем новые напоминания
            # check_and_schedule_reminders учитывает флаги reminder_*_sent в БД
            if not passenger.is_met:
                await check_and_schedule_reminders(
                    passenger_id=passenger.id,
                    arrival_date=passenger.arrival_date,
                    arrival_time=passenger.arrival_time,
                    bot_token=bot_token,
                    session_pool=_session_pool,
                )
            else:
                logger.info(f"Passenger {passenger.id} is met, no new reminders scheduled.")
        except Exception as e:
            logger.error(f"Failed to reschedule reminders: {e}", exc_info=True)
    
    # Формируем ФИО для ответа
    full_name_parts = [passenger.last_name, passenger.first_name]
    if passenger.patronymic:
        full_name_parts.append(passenger.patronymic)
    full_name = " ".join(full_name_parts)
    
    return {
        "id": passenger.id,
        "full_name": full_name,
        "last_name": passenger.last_name,
        "first_name": passenger.first_name,
        "patronymic": passenger.patronymic,
        "transport_type": passenger.transport_type.value,
        "arrival_date": passenger.arrival_date.isoformat(),
        "arrival_time": passenger.arrival_time.strftime("%H:%M"),
        "message": "Пассажир успешно обновлен",
    }


@router.patch("/{passenger_id}/mark-met")
async def mark_passenger_as_met(
    passenger_id: int,
    telegram_id: int,
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Mark passenger as met by greeter."""
    from datetime import datetime
    
    # Проверяем, что пользователь существует и является встречающим
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.role != UserRole.GREETER:
        raise HTTPException(
            status_code=403,
            detail="Only greeters can mark passengers as met"
        )
    
    # Получаем пассажира
    passenger = await session.scalar(
        select(Passenger).where(Passenger.id == passenger_id)
    )
    if passenger is None:
        raise HTTPException(status_code=404, detail="Passenger not found")
    
    if passenger.is_met:
        raise HTTPException(
            status_code=400,
            detail="Passenger is already marked as met"
        )
    
    # Отмечаем как встреченного
    passenger.is_met = True
    passenger.met_at = datetime.now()
    
    await session.commit()
    await session.refresh(passenger)
    
    # Отменяем все запланированные напоминания, так как пассажир уже встречен
    try:
        from app.services.reminder_scheduler import cancel_passenger_reminders
        cancel_passenger_reminders(passenger_id)
    except Exception as e:
        logger.error(f"Failed to cancel reminders: {e}", exc_info=True)
    
    return {
        "id": passenger.id,
        "is_met": passenger.is_met,
        "met_at": passenger.met_at.isoformat() if passenger.met_at else None,
    }


async def _send_ticket_file(
    passenger_id: int,
    telegram_id: int,
    file_path: Path,
    filename: str,
    passenger_name: str,
    bot_token: str,
) -> None:
    """Send ticket file via Telegram (background task)."""
    try:
        from aiogram import Bot
        from aiogram.client.default import DefaultBotProperties
        from aiogram.enums.parse_mode import ParseMode
        from aiogram.types import FSInputFile
        from aiogram.client.session.aiohttp import AiohttpSession
        from aiohttp import ClientTimeout
        
        # Создаем таймаут для больших файлов
        timeout = ClientTimeout(total=600, connect=60)  # 10 минут на всю операцию, 1 минута на подключение
        
        # Создаем сессию с увеличенным таймаутом
        session = AiohttpSession(timeout=timeout)
        
        bot = Bot(
            token=bot_token,
            session=session,
            default=DefaultBotProperties(
                parse_mode=ParseMode.HTML,
                link_preview_is_disabled=True,
            ),
        )
        
        file_input = FSInputFile(path=str(file_path), filename=filename)
        
        await bot.send_document(
            chat_id=telegram_id,
            document=file_input,
            caption=f"📄 Билет пассажира: {passenger_name}",
            request_timeout=600,  # 10 минут таймаут
        )
        
        logger.info(f"Ticket sent successfully to {telegram_id}")
        
        await bot.session.close()
    except Exception as e:
        logger.error(f"Failed to send ticket via Telegram: {e}", exc_info=True)
        # Не пробрасываем исключение, чтобы не ломать background task


@router.post("/{passenger_id}/send-ticket")
async def send_ticket_via_telegram(
    background_tasks: BackgroundTasks,
    passenger_id: int,
    telegram_id: int,
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Send ticket file to user via Telegram Bot."""
    from pathlib import Path
    from app.services.telegram_notifications import create_bot_instance
    from app.db.config.env.telegram import TelegramConfig
    
    # Проверяем, что пользователь существует
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Получаем пассажира
    passenger = await session.scalar(
        select(Passenger).where(Passenger.id == passenger_id)
    )
    if passenger is None:
        raise HTTPException(status_code=404, detail="Passenger not found")
    
    # Получаем путь к файлу
    ticket_url = passenger.ticket_url
    logger.info(f"Ticket URL: {ticket_url}")
    
    if ticket_url.startswith("/static/uploads/"):
        filename = ticket_url.replace("/static/uploads/", "")
        file_path = UPLOAD_DIR / filename
    else:
        raise HTTPException(status_code=400, detail=f"Invalid ticket URL: {ticket_url}")
    
    logger.info(f"Looking for file: {file_path}")
    
    if not file_path.exists():
        # Пробуем найти файл по части имени (на случай проблем с именем)
        logger.warning(f"File not found at {file_path}, searching in {UPLOAD_DIR}")
        matching_files = list(UPLOAD_DIR.glob(f"ticket_*{passenger.id}*"))
        if matching_files:
            file_path = matching_files[0]
            filename = file_path.name
            logger.info(f"Found matching file: {file_path}")
        else:
            raise HTTPException(status_code=404, detail=f"Ticket file not found: {file_path}")
    
    # Проверяем размер файла
    file_size = file_path.stat().st_size
    logger.info(f"File size: {file_size} bytes")
    
    if file_size == 0:
        raise HTTPException(status_code=400, detail="Ticket file is empty")
    
    if file_size > 50 * 1024 * 1024:  # 50 MB лимит Telegram
        raise HTTPException(status_code=400, detail="Файл билета слишком большой (максимум 50 МБ)")
    
    # Убеждаемся, что filename не пустой
    if not filename or filename.strip() == "":
        filename = f"ticket_{passenger.id}.jpg"
    
    # Получаем токен бота
    telegram_config = TelegramConfig()
    bot_token = telegram_config.bot_token.get_secret_value()
    
    passenger_name = f"{passenger.last_name} {passenger.first_name}"
    
    # Отправляем файл в фоне, чтобы не блокировать ответ API
    logger.info(f"Queueing file for sending: {file_path} as {filename} ({file_size} bytes)")
    background_tasks.add_task(
        _send_ticket_file,
        passenger_id=passenger_id,
        telegram_id=telegram_id,
        file_path=file_path,
        filename=filename,
        passenger_name=passenger_name,
        bot_token=bot_token,
    )
    
    return {
        "status": "queued",
        "message": "Файл отправляется. Вы получите его в Telegram в течение нескольких минут."
    }

