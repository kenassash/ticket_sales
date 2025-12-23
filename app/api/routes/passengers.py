"""Passengers API routes."""

import json
import logging
import os
import tempfile
import zipfile
from datetime import date, time
from pathlib import Path
from time import time as unix_time
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_async_session
from app.db.enums import Coordinator, Destination, DestinationDetail, TransportType, UserRole
from app.db.models import Passenger, User
from app.db.session import SessionPool
from app.schemas.passenger import PassengerCreate, PassengerUpdate
from app.services.telegram_notifications import (
    # notify_greeters_about_passenger,  # Отключено: встречающие не получают уведомления о новых пассажирах
    notify_greeters_about_passenger_update,
    notify_managers_and_admins_about_new_passenger,
)
from aiogram.types import FSInputFile

logger = logging.getLogger(__name__)

UPLOAD_DIR = Path("static/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

router = APIRouter(prefix="/api/passengers", tags=["passengers"])


class GreeterSummaryRequest(BaseModel):
    telegram_id: int
    date: date


async def _save_ticket_file(upload: UploadFile, passenger_dir: Path) -> str:
    """Save uploaded ticket file to passenger directory and return relative URL."""
    # Создаем папку для пассажира, если её нет
    passenger_dir.mkdir(parents=True, exist_ok=True)
    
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
        elif "pdf" in content_type:
            extension = ".pdf"
        else:
            extension = ".bin"  # По умолчанию для неизвестных типов
    
    # Очищаем имя файла от недопустимых символов
    safe_filename = "".join(c for c in original_filename if c.isalnum() or c in "._-")[:50]
    if not safe_filename or safe_filename == "":
        safe_filename = "ticket"
    
    filename = f"ticket_{int(unix_time())}_{safe_filename}{extension}".replace(" ", "_")
    file_path = passenger_dir / filename
    
    # Читаем и сохраняем файл
    content = await upload.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Загруженный файл пустой.")
    
    file_path.write_bytes(content)
    
    # Проверяем, что файл сохранился
    if not file_path.exists():
        raise HTTPException(status_code=500, detail="Не удалось сохранить файл билета")
    
    file_size = file_path.stat().st_size
    if file_size == 0:
        # Удаляем пустой файл
        file_path.unlink()
        raise HTTPException(status_code=400, detail="Файл билета пустой.")
    
    # Возвращаем путь относительно корня проекта
    relative_path = file_path.relative_to(Path("."))
    logger.info(f"Ticket file saved: {relative_path}, size: {file_size} bytes")
    return f"/{relative_path.as_posix()}"


async def _save_passport_file(upload: UploadFile, passenger_dir: Path) -> str:
    """Save uploaded passport photo file to passenger directory and return relative URL."""
    # Создаем папку для пассажира, если её нет
    passenger_dir.mkdir(parents=True, exist_ok=True)
    
    # Получаем расширение из оригинального имени или из content-type
    original_filename = upload.filename or "passport"
    extension = Path(original_filename).suffix
    if not extension:
        # Пробуем определить по content-type
        content_type = upload.content_type or ""
        if "jpeg" in content_type or "jpg" in content_type:
            extension = ".jpg"
        elif "png" in content_type:
            extension = ".png"
        elif "pdf" in content_type:
            extension = ".pdf"
        else:
            extension = ".bin"  # По умолчанию для неизвестных типов
    
    # Очищаем имя файла от недопустимых символов
    safe_filename = "".join(c for c in original_filename if c.isalnum() or c in "._-")[:50]
    if not safe_filename or safe_filename == "":
        safe_filename = "passport"
    
    filename = f"passport_{int(unix_time())}_{safe_filename}{extension}".replace(" ", "_")
    file_path = passenger_dir / filename
    
    # Читаем и сохраняем файл
    content = await upload.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Загруженный файл паспорта пустой.")
    
    file_path.write_bytes(content)
    
    # Проверяем, что файл сохранился
    if not file_path.exists():
        raise HTTPException(status_code=500, detail="Не удалось сохранить файл паспорта")
    
    file_size = file_path.stat().st_size
    if file_size == 0:
        # Удаляем пустой файл
        file_path.unlink()
        raise HTTPException(status_code=400, detail="Файл паспорта пустой.")
    
    # Возвращаем путь относительно корня проекта
    # file_path = static/uploads/passenger_X/filename
    # Нужно получить static/uploads/passenger_X/filename
    relative_path = file_path.relative_to(Path("."))
    logger.info(f"Passport file saved: {relative_path}, size: {file_size} bytes")
    return f"/{relative_path.as_posix()}"


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_passenger(
    request: Request,
    background_tasks: BackgroundTasks,
    last_name: Optional[str] = Form(None),
    first_name: str = Form(...),
    patronymic: Optional[str] = Form(None),
    phone_number: Optional[str] = Form(None),
    people_count: int = Form(1),
    comment: Optional[str] = Form(None),
    transport_type: TransportType = Form(...),
    departure_date: Optional[date] = Form(None),  # Скрыто, но оставляем для совместимости
    arrival_date: date = Form(...),
    arrival_time: time = Form(...),
    flight_number: Optional[str] = Form(None),  # Скрыто
    train_number: Optional[str] = Form(None),  # Скрыто
    carriage_number: Optional[str] = Form(None),  # Скрыто
    coordinator: Optional[Coordinator] = Form(None),
    destination: Optional[Destination] = Form(None),
    destination_detail: Optional[DestinationDetail] = Form(None),
    manager_telegram_id: int = Form(...),
    greeter_telegram_id: Optional[int] = Form(None),  # Скрыто, не используется
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, int]:
    """Create passenger from Mini App form."""
    manager = await session.scalar(
        select(User).where(User.telegram_id == manager_telegram_id)
    )
    if manager is None:
        raise HTTPException(status_code=404, detail="Manager not found")
    if manager.role not in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(
            status_code=403,
            detail="Only managers, admins or owners can create passengers"
        )

    # Валидация транспорта временно отключена (поля flight_number, train_number, carriage_number скрыты)
    # Для SELF_CAR и SELF номера не требуются

    # Валидация destination и destination_detail
    logger.info(f"Destination: {destination}, DestinationDetail: {destination_detail}")
    if destination:
        if not destination_detail:
            raise HTTPException(
                status_code=400,
                detail=f"Для {destination.value} необходимо выбрать детали места назначения",
            )
        # Логируем значения для отладки
        logger.info(f"Validating destination_detail: {destination_detail.value if destination_detail else None} for destination: {destination.value}")
        
        if destination == Destination.HEIHE:
            valid_details = (DestinationDetail.BKM, DestinationDetail.POLYCLINIC_1)
            logger.info(f"Valid details for HEIHE: {[d.value for d in valid_details]}")
            if destination_detail not in valid_details:
                raise HTTPException(
                    status_code=400,
                    detail=f"Для Хэйхэ выберите БКМ или 1-ая Поликлиника. Получено: {destination_detail.value if destination_detail else None}",
                )
        elif destination == Destination.UDALYANCHI:
            valid_details = (DestinationDetail.SINHUA, DestinationDetail.RABOCHIY)
            logger.info(f"Valid details for UDALYANCHI: {[d.value for d in valid_details]}")
            if destination_detail not in valid_details:
                raise HTTPException(
                    status_code=400,
                    detail=f"Для Удалянчи выберите СинХуа или Рабочий. Получено: {destination_detail.value if destination_detail else None}",
                )

    # Если departure_date не указан, используем arrival_date (для совместимости)
    if departure_date is None:
        departure_date = arrival_date

    # Сначала создаем пассажира, чтобы получить его ID
    passenger = Passenger(
        last_name=last_name,
        first_name=first_name,
        patronymic=patronymic if patronymic and patronymic.strip() else None,
        phone_number=phone_number if phone_number and phone_number.strip() else None,
        comment=comment if comment and comment.strip() else None,
        passport_photos=None,  # Временно, обновим после сохранения файлов
        people_count=people_count,
        transport_type=transport_type,
        departure_date=departure_date,
        arrival_date=arrival_date,
        arrival_time=arrival_time,
        flight_number=flight_number if flight_number and flight_number.strip() else None,
        train_number=train_number if train_number and train_number.strip() else None,
        carriage_number=carriage_number if carriage_number and carriage_number.strip() else None,
        ticket_files=None,  # Будет обновлено после сохранения файлов, если билеты переданы
        coordinator=coordinator,
        destination=destination,
        destination_detail=destination_detail,
        manager_id=manager.id,
        greeter_id=None,  # Согласно ТЗ, связь с встречающим не делаем
    )

    session.add(passenger)
    await session.commit()
    await session.refresh(passenger)

    # Теперь создаем папку для пассажира и сохраняем файлы
    passenger_dir = UPLOAD_DIR / f"passenger_{passenger.id}"
    passenger_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Created passenger directory: {passenger_dir}")

    # Получаем и сохраняем все файлы билетов
    ticket_files_urls = []
    try:
        form_data = await request.form()
        ticket_files_raw = form_data.getlist("ticket_files")
        
        for item in ticket_files_raw:
            if hasattr(item, 'filename') and item.filename:
                try:
                    ticket_url = await _save_ticket_file(item, passenger_dir)
                    ticket_files_urls.append(ticket_url)
                    logger.debug(f"Saved ticket file: {ticket_url}")
                except Exception as e:
                    logger.error(f"Failed to save ticket file {item.filename}: {e}", exc_info=True)
    except Exception as e:
        logger.error(f"Error processing ticket files: {e}", exc_info=True)
    

    # Получаем и сохраняем все файлы паспорта
    passport_photos_urls = []
    try:
        # Получаем multipart form data (включая файлы)
        form_data = await request.form()
        
        # В FastAPI/Starlette файлы приходят через form_data как UploadFile объекты
        # Получаем все значения с именем "passport_files"
        passport_files_raw = form_data.getlist("passport_files")
        
        for item in passport_files_raw:
            # Проверяем, является ли это UploadFile
            # В starlette это будет объект с атрибутами filename, file, headers
            if hasattr(item, 'filename') and item.filename:
                try:
                    # Используем item напрямую как UploadFile
                    passport_url = await _save_passport_file(item, passenger_dir)
                    passport_photos_urls.append(passport_url)
                    logger.debug(f"Saved passport file: {passport_url}")
                except Exception as e:
                    logger.error(f"Failed to save passport file {item.filename}: {e}", exc_info=True)
    except Exception as e:
        logger.error(f"Error processing passport files: {e}", exc_info=True)
        # Не прерываем выполнение, если файлы не удалось обработать
    

    # Обновляем пути к файлам в БД
    passenger.ticket_files = ticket_files_urls if ticket_files_urls else None
    passenger.passport_photos = passport_photos_urls if passport_photos_urls else None
    await session.commit()
    await session.refresh(passenger)

    # Отправляем уведомления всем встречающим в фоне
    # ОТКЛЮЧЕНО: встречающие не получают уведомления о новых пассажирах
    # try:
    #     # Получаем токен бота из конфигурации
    #     from app.db.config.env.telegram import TelegramConfig
    #     from app.api.deps import _session_pool
    #     from app.services.reminder_scheduler import schedule_passenger_reminders
    #     
    #     telegram_config = TelegramConfig()
    #     bot_token = telegram_config.bot_token.get_secret_value()
    #     
    #     # Добавляем задачу в фон (не блокируем ответ)
    #     background_tasks.add_task(
    #         notify_greeters_about_passenger,
    #         passenger_id=passenger.id,
    #         manager_telegram_id=manager.telegram_id,
    #         bot_token=bot_token,
    #         session_pool=_session_pool,
    #     )
    
    # Отправляем уведомления менеджерам и администраторам
    try:
        # Получаем токен бота из конфигурации
        from app.db.config.env.telegram import TelegramConfig
        from app.api.deps import _session_pool
        from app.services.reminder_scheduler import schedule_passenger_reminders
        
        telegram_config = TelegramConfig()
        bot_token = telegram_config.bot_token.get_secret_value()
        
        # Отправляем уведомления менеджерам и администраторам
        background_tasks.add_task(
            notify_managers_and_admins_about_new_passenger,
            passenger_id=passenger.id,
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
    """Get list of passengers for manager (only own if manager, all if admin/owner)."""
    # Проверяем, что пользователь существует
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.role not in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(
            status_code=403,
            detail="Only managers, admins and owners can access this endpoint"
        )
    
    # Получаем пассажиров, отсортированных по дате прибытия
    query = (
        select(Passenger)
        .options(
            selectinload(Passenger.manager),
            selectinload(Passenger.greeter),
        )
        .order_by(Passenger.arrival_date, Passenger.arrival_time)
    )
    # Обычный менеджер видит только своих пассажиров; старший менеджер/админ/владелец – всех
    if user.role == UserRole.MANAGER:
        query = query.where(Passenger.manager_id == user.id)

    result = await session.execute(query)
    passengers = result.scalars().all()
    
    # Формируем ответ
    passengers_data = []
    for passenger in passengers:
        # Формируем ФИО
        full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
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
            "phone_number": passenger.phone_number,
            "comment": passenger.comment,
            "passport_photos": passenger.passport_photos or [],
            "people_count": passenger.people_count,
            "transport": transport_info,
            "transport_type": passenger.transport_type.value,
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "ticket_files": passenger.ticket_files or [],
            "coordinator": passenger.coordinator.value if passenger.coordinator else None,
            "destination": passenger.destination.value if passenger.destination else None,
            "destination_detail": passenger.destination_detail.value if passenger.destination_detail else None,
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
    """Get list of passengers for greeter (last 7 days and next 7 days)."""
    from datetime import date, timedelta
    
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
    
    # Вычисляем диапазон дат: последние 7 дней и следующие 7 дней
    today = date.today()
    start_date = today - timedelta(days=7)
    end_date = today + timedelta(days=7)
    
    # Получаем всех пассажиров в этом диапазоне (включая встреченных), отсортированных по дате прибытия
    result = await session.execute(
        select(Passenger)
        .options(
            selectinload(Passenger.manager),
        )
        .where(
            Passenger.arrival_date >= start_date,
            Passenger.arrival_date <= end_date,
        )
        .order_by(Passenger.arrival_date, Passenger.arrival_time)
    )
    passengers = result.scalars().all()
    
    # Формируем ответ
    passengers_data = []
    for passenger in passengers:
        # Формируем ФИО
        full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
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
        
        # Получаем username менеджера (если связь загружена)
        manager_username = None
        if passenger.manager:
            manager_username = passenger.manager.username
        
        passengers_data.append({
            "id": passenger.id,
            "full_name": full_name,
            "last_name": passenger.last_name,
            "first_name": passenger.first_name,
            "patronymic": passenger.patronymic,
            "phone_number": passenger.phone_number,
            "comment": passenger.comment,
            "passport_photos": passenger.passport_photos or [],
            "people_count": passenger.people_count,
            "transport": transport_info,
            "transport_type": passenger.transport_type.value,
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "ticket_files": passenger.ticket_files or [],
            "coordinator": passenger.coordinator.value if passenger.coordinator else None,
            "destination": passenger.destination.value if passenger.destination else None,
            "destination_detail": passenger.destination_detail.value if passenger.destination_detail else None,
            "manager_username": manager_username,
            "created_at": passenger.created_at.isoformat(),
        })
    
    return passengers_data


@router.post("/greeter-summary")
async def send_greeter_summary(
    payload: GreeterSummaryRequest,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Send summary for selected date to greeter's chat."""
    now_ts = unix_time()

    # Проверяем, что пользователь существует и является встречающим
    user = await session.scalar(select(User).where(User.telegram_id == payload.telegram_id))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role != UserRole.GREETER:
        raise HTTPException(status_code=403, detail="Only greeters can request summary")

    # Получаем всех пассажиров на выбранную дату (включая встреченных, для просмотра истории)
    result = await session.execute(
        select(Passenger)
        .where(
            Passenger.arrival_date == payload.date,
        )
        .order_by(Passenger.arrival_time)
    )
    passengers = result.scalars().all()

    # Если нет пассажиров, сообщаем
    from app.db.config.env.telegram import TelegramConfig
    from app.services.telegram_notifications import create_bot_instance

    telegram_config = TelegramConfig()
    bot_token = telegram_config.bot_token.get_secret_value()
    bot = create_bot_instance(bot_token)

    try:
        if not passengers:
            await bot.send_message(payload.telegram_id, "На выбранную дату пассажиров нет.")
            return {"detail": "Sent: no passengers"}

        def fmt_date(d: date) -> str:
            return d.strftime("%d.%m.%Y")

        def make_absolute(url: str) -> str:
            if url.startswith("http://") or url.startswith("https://"):
                return url
            base = str(request.base_url).rstrip("/")
            if not url.startswith("/"):
                url = "/" + url
            return f"{base}{url}"

        def fmt_links(urls: list[str], title: str) -> str:
            if not urls:
                return f"- {title}: нет ссылок"
            links_str = "; ".join([f"<a href=\"{make_absolute(u)}\">{title} {idx+1}</a>" for idx, u in enumerate(urls)])
            return f"- {title}: {links_str}"

        lines = []
        attachments: list[tuple[str, list[Path]]] = []  # (caption, files)
        total_people = 0
        plane_count = 0
        train_count = 0

        def to_local_path(url: str) -> Path | None:
            """Try to convert stored URL (relative or absolute) to local filesystem path."""
            if url.startswith("http://") or url.startswith("https://"):
                try:
                    from urllib.parse import urlsplit

                    parsed = urlsplit(url)
                    path_part = parsed.path.lstrip("/")
                    local_path = Path(path_part)
                    return local_path if local_path.exists() else None
                except Exception:
                    return None
            # relative
            rel_path = Path(url.lstrip("/"))
            return rel_path if rel_path.exists() else None

        for idx, p in enumerate(passengers):
            full_name = " ".join([part for part in [p.last_name, p.first_name, p.patronymic] if part])
            transport_label = ""
            if p.transport_type == TransportType.PLANE:
                transport_label = "Самолёт"
                plane_count += 1
            elif p.transport_type == TransportType.TRAIN:
                transport_label = "Поезд"
                train_count += 1
            elif p.transport_type == TransportType.SELF_CAR:
                transport_label = "Самостоятельно на машине"
            elif p.transport_type == TransportType.SELF:
                transport_label = "Самостоятельно"

            total_people += p.people_count or 0

            # Собираем локальные файлы для архива
            local_files: list[Path] = []
            for url in (p.ticket_files or []) + (p.passport_photos or []):
                path_local = to_local_path(url)
                if path_local:
                    local_files.append(path_local)

            doc_status = "- Скачать все документы: нет файлов"
            if local_files:
                doc_status = "- Скачать все документы: отправлю архивом"
                attachments.append((full_name or "Документы", local_files))

            lines.append(
                "\n".join([
                    f"- {fmt_date(p.arrival_date)}",
                    f"- {full_name}",
                    f"- {p.phone_number or '—'}",
                    f"- Количество людей - {p.people_count}",
                    f"- {transport_label} {p.arrival_time.strftime('%H:%M')}",
                    f"- Комментарий: {p.comment or '—'}",
                    fmt_links(p.ticket_files or [], "Билеты"),
                    fmt_links(p.passport_photos or [], "Паспорта"),
                    doc_status,
                ])
            )
            # Добавляем разделитель только между пассажирами, если их несколько
            if len(passengers) > 1 and idx != len(passengers) - 1:
                lines.append("______________________________________")

        # Итоговый блок
        lines.append("")
        lines.append(fmt_date(payload.date))
        lines.append("")
        lines.append(f"Количество человек - {total_people}")
        lines.append(f"Самолет - {plane_count}")
        lines.append(f"Поезд - {train_count}")

        message = "\n".join(lines)

        await bot.send_message(payload.telegram_id, message, disable_web_page_preview=True)

        # Отправляем архивы с документами, если есть файлы
        for caption, files in attachments:
            # Создаем временный zip
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                with zipfile.ZipFile(tmp.name, "w") as zf:
                    used_names = set()
                    for idx_file, path in enumerate(files):
                        arcname = path.name
                        if arcname in used_names:
                            # Добавляем индекс, чтобы избежать дубликатов
                            arcname = f"{path.stem}_{idx_file}{path.suffix}"
                        used_names.add(arcname)
                        zf.write(path, arcname=arcname)
                zip_path = tmp.name
            try:
                await bot.send_document(
                    payload.telegram_id,
                    FSInputFile(zip_path),
                    caption=f"Документы: {caption}",
                )
            finally:
                if os.path.exists(zip_path):
                    os.remove(zip_path)

        return {"detail": "Sent"}
    finally:
        # Закрываем сессию бота, чтобы не оставлять открытые соединения
        await bot.session.close()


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
    if user.role not in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER):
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
    
    # Обычный менеджер может просматривать только своих пассажиров; старший менеджер - всех
    if user.role == UserRole.MANAGER and passenger.manager_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Access denied. Managers can only access their own passengers."
        )
    
    # Формируем ФИО
    full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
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
    # Для SELF_CAR и SELF transport_info остается пустым
    
    return {
            "id": passenger.id,
            "full_name": full_name,
            "last_name": passenger.last_name,
            "first_name": passenger.first_name,
            "patronymic": passenger.patronymic,
            "phone_number": passenger.phone_number,
            "comment": passenger.comment,
            "passport_photos": passenger.passport_photos or [],
            "people_count": passenger.people_count,
            "transport_type": passenger.transport_type.value,
            "transport": transport_info,
            "departure_date": passenger.departure_date.isoformat(),
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "flight_number": passenger.flight_number,
            "train_number": passenger.train_number,
            "carriage_number": passenger.carriage_number,
            "ticket_files": passenger.ticket_files or [],
            "coordinator": passenger.coordinator.value if passenger.coordinator else None,
            "destination": passenger.destination.value if passenger.destination else None,
            "destination_detail": passenger.destination_detail.value if passenger.destination_detail else None,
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
    request: Request,
    background_tasks: BackgroundTasks,
    telegram_id: int = Query(...),
    last_name: Optional[str] = Form(None),
    first_name: Optional[str] = Form(None),
    patronymic: Optional[str] = Form(None),
    phone_number: Optional[str] = Form(None),
    people_count: Optional[int] = Form(None),
    comment: Optional[str] = Form(None),
    transport_type: Optional[TransportType] = Form(None),
    departure_date: Optional[date] = Form(None),
    arrival_date: Optional[date] = Form(None),
    arrival_time: Optional[time] = Form(None),
    flight_number: Optional[str] = Form(None),
    train_number: Optional[str] = Form(None),
    carriage_number: Optional[str] = Form(None),
    coordinator: Optional[Coordinator] = Form(None),
    destination: Optional[Destination] = Form(None),
    destination_detail: Optional[DestinationDetail] = Form(None),
    is_met: Optional[bool] = Form(None),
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
    if user.role not in (UserRole.MANAGER, UserRole.SENIOR_MANAGER, UserRole.ADMIN, UserRole.OWNER):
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
    
    # Обычный менеджер может изменять только своих пассажиров; старший менеджер - всех
    if user.role == UserRole.MANAGER and passenger.manager_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Access denied. Managers can only modify their own passengers."
        )
    
    # Сохраняем старые значения для проверки изменений
    old_arrival_date = passenger.arrival_date
    old_arrival_time = passenger.arrival_time
    old_is_met = passenger.is_met
    old_transport_type = passenger.transport_type
    
    # Обновляем поля, если они переданы
    changed = False
    if last_name is not None:
        passenger.last_name = last_name
        changed = True
    if first_name is not None:
        passenger.first_name = first_name
        changed = True
    if patronymic is not None:
        passenger.patronymic = patronymic if patronymic.strip() else None
        changed = True
    if phone_number is not None:
        passenger.phone_number = phone_number if phone_number.strip() else None
        changed = True
    if comment is not None:
        passenger.comment = comment if comment.strip() else None
        changed = True
    if people_count is not None:
        passenger.people_count = people_count
        changed = True
    
    if transport_type is not None:
        passenger.transport_type = transport_type
        changed = True
    
    if departure_date is not None:
        passenger.departure_date = departure_date
        changed = True
    if arrival_date is not None:
        passenger.arrival_date = arrival_date
        changed = True
    if arrival_time is not None:
        passenger.arrival_time = arrival_time
        changed = True
    
    # Обновляем данные транспорта (поля flight_number, train_number, carriage_number скрыты, но сохраняем значения)
    # Если переданы значения, обновляем их, иначе оставляем существующие
    if flight_number is not None:
        passenger.flight_number = flight_number if flight_number.strip() else None
        changed = True
    if train_number is not None:
        passenger.train_number = train_number if train_number.strip() else None
        changed = True
    if carriage_number is not None:
        passenger.carriage_number = carriage_number if carriage_number.strip() else None
        changed = True
    
    # Обновляем статус встречи
    if is_met is not None:
        from datetime import datetime
        passenger.is_met = is_met
        if is_met and not passenger.met_at:
            passenger.met_at = datetime.now()
        elif not is_met:
            passenger.met_at = None
            passenger.greeter_id = None
        changed = True
    
    # Обновляем координатор, место назначения
    if coordinator is not None:
        passenger.coordinator = coordinator
    if destination is not None:
        passenger.destination = destination
    if destination_detail is not None:
        passenger.destination_detail = destination_detail
    
    # Валидация destination и destination_detail
    if passenger.destination:
        if passenger.destination == Destination.HEIHE:
            if passenger.destination_detail and passenger.destination_detail not in (DestinationDetail.BKM, DestinationDetail.POLYCLINIC_1):
                raise HTTPException(
                    status_code=400,
                    detail="Для Хэйхэ выберите БКМ или 1-ая Поликлиника",
                )
        elif passenger.destination == Destination.UDALYANCHI:
            if passenger.destination_detail and passenger.destination_detail not in (DestinationDetail.SINHUA, DestinationDetail.RABOCHIY):
                raise HTTPException(
                    status_code=400,
                    detail="Для Удалянчи выберите СинХуа или Рабочий",
                )
    
    # Обновляем билеты и фото паспортов, если переданы новые файлы
    form_data = await request.form()
    ticket_files_raw = form_data.getlist("ticket_files")
    passport_files_raw = form_data.getlist("passport_files")
    
    # Проверяем, переданы ли обновленные списки URL (после удаления файлов на клиенте)
    current_ticket_files_json = form_data.get("current_ticket_files")
    current_passport_photos_json = form_data.get("current_passport_photos")
    
    
    passenger_dir = UPLOAD_DIR / f"passenger_{passenger.id}"
    passenger_dir.mkdir(parents=True, exist_ok=True)
    
    # Обновляем билеты
    if current_ticket_files_json:
        # Если передан обновленный список URL (после удаления), используем его
        try:
            ticket_files_urls = json.loads(current_ticket_files_json)
        except Exception as e:
            logger.error(f"Failed to parse current_ticket_files JSON: {e}")
            # Fallback: используем существующие файлы
            ticket_files_urls = list(passenger.ticket_files) if passenger.ticket_files else []
    elif ticket_files_raw:
        # Если переданы новые файлы, добавляем к существующим
        if passenger.ticket_files:
            ticket_files_urls = list(passenger.ticket_files) if isinstance(passenger.ticket_files, list) else []
        else:
            ticket_files_urls = []
    else:
        # Если ничего не передано, оставляем существующие
        ticket_files_urls = list(passenger.ticket_files) if passenger.ticket_files else []
    
    # Добавляем новые файлы билетов к обновленному списку, если они переданы
    if ticket_files_raw:
        for item in ticket_files_raw:
            if hasattr(item, 'filename') and item.filename:
                try:
                    ticket_url = await _save_ticket_file(item, passenger_dir)
                    ticket_files_urls.append(ticket_url)
                    logger.debug(f"Saved new ticket file: {ticket_url}")
                except Exception as e:
                    logger.error(f"Failed to save ticket file {item.filename}: {e}", exc_info=True)
        changed = True
    
    # Обновляем список билетов, если были изменения (передан обновленный список или новые файлы)
    if current_ticket_files_json or ticket_files_raw:
        passenger.ticket_files = ticket_files_urls if ticket_files_urls else None
        changed = True
    
    # Обновляем фото паспортов
    if current_passport_photos_json:
        # Если передан обновленный список URL (после удаления), используем его
        try:
            passport_photos_urls = json.loads(current_passport_photos_json)
        except Exception as e:
            logger.error(f"Failed to parse current_passport_photos JSON: {e}")
            # Fallback: используем существующие файлы
            passport_photos_urls = list(passenger.passport_photos) if passenger.passport_photos else []
    elif passport_files_raw:
        # Если переданы новые файлы, добавляем к существующим
        if passenger.passport_photos:
            passport_photos_urls = list(passenger.passport_photos) if isinstance(passenger.passport_photos, list) else []
        else:
            passport_photos_urls = []
    else:
        # Если ничего не передано, оставляем существующие
        passport_photos_urls = list(passenger.passport_photos) if passenger.passport_photos else []
    
    # Добавляем новые файлы паспортов к обновленному списку, если они переданы
    if passport_files_raw:
        for item in passport_files_raw:
            if hasattr(item, 'filename') and item.filename:
                try:
                    passport_url = await _save_passport_file(item, passenger_dir)
                    passport_photos_urls.append(passport_url)
                    logger.debug(f"Saved new passport file: {passport_url}")
                except Exception as e:
                    logger.error(f"Failed to save passport file {item.filename}: {e}", exc_info=True)
        changed = True
    
    # Обновляем список фото паспортов, если были изменения (передан обновленный список или новые файлы)
    if current_passport_photos_json or passport_files_raw:
        passenger.passport_photos = passport_photos_urls if passport_photos_urls else None
        changed = True
    
    # Валидация данных транспорта временно отключена (поля flight_number, train_number, carriage_number скрыты)
    # Для SELF_CAR и SELF номера не требуются
    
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
    
    # Если были изменения — уведомляем встречающих
    if changed:
        try:
            from app.db.config.env.telegram import TelegramConfig
            from app.api.deps import _session_pool
            telegram_config = TelegramConfig()
            bot_token = telegram_config.bot_token.get_secret_value()
            background_tasks.add_task(
                notify_greeters_about_passenger_update,
                passenger_id=passenger.id,
                bot_token=bot_token,
                session_pool=_session_pool,
            )
        except Exception as e:
            logger.error(f"Failed to notify greeters about update: {e}", exc_info=True)

    # Формируем ФИО для ответа
    full_name_parts = [part for part in [passenger.last_name, passenger.first_name, passenger.patronymic] if part]
    full_name = " ".join(full_name_parts)
    
    return {
        "id": passenger.id,
        "full_name": full_name,
        "last_name": passenger.last_name,
        "first_name": passenger.first_name,
        "patronymic": passenger.patronymic,
        "phone_number": passenger.phone_number,
        "comment": passenger.comment,
        "passport_photos": passenger.passport_photos or [],
        "ticket_files": passenger.ticket_files or [],
        "people_count": passenger.people_count,
        "transport_type": passenger.transport_type.value,
        "coordinator": passenger.coordinator.value if passenger.coordinator else None,
        "destination": passenger.destination.value if passenger.destination else None,
        "destination_detail": passenger.destination_detail.value if passenger.destination_detail else None,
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



