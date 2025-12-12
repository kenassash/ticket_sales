"""Admin API routes."""

import logging
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_async_session
from app.db.enums import TransportType, UserRole
from app.db.models import Passenger, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])


async def verify_admin(telegram_id: int, session: AsyncSession) -> User:
    """Verify that user is admin."""
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.role not in (UserRole.ADMIN, UserRole.OWNER):
        raise HTTPException(status_code=403, detail="Access denied. Admin role required.")
    
    return user


@router.get("/users")
async def list_all_users(
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> list[dict]:
    """Get list of all users (admin only)."""
    await verify_admin(telegram_id, session)
    
    result = await session.execute(
        select(User).order_by(User.created_at.desc())
    )
    users = result.scalars().all()
    
    return [
        {
            "id": user.id,
            "telegram_id": user.telegram_id,
            "username": user.username,
            "role": user.role.value,
            "created_at": user.created_at.isoformat(),
        }
        for user in users
    ]


@router.get("/stats")
async def get_stats(
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Return aggregated stats for admin."""
    await verify_admin(telegram_id, session)

    dest_rows = await session.execute(
        select(
            Passenger.destination,
            func.count(),
            func.coalesce(func.sum(Passenger.people_count), 0),
        ).group_by(Passenger.destination)
    )
    destination_stats = []
    for dest, cnt, ppl in dest_rows:
        destination_stats.append({
            "destination": dest.value if dest else None,
            "count": cnt,
            "people": ppl,
        })

    detail_rows = await session.execute(
        select(
            Passenger.destination_detail,
            func.count(),
            func.coalesce(func.sum(Passenger.people_count), 0),
        ).group_by(Passenger.destination_detail)
    )
    destination_detail_stats = []
    for det, cnt, ppl in detail_rows:
        destination_detail_stats.append({
            "detail": det.value if det else None,
            "count": cnt,
            "people": ppl,
        })

    manager_rows = await session.execute(
        select(
            User.username,
            func.count(Passenger.id),
            func.coalesce(func.sum(Passenger.people_count), 0),
        )
        .join(User, User.id == Passenger.manager_id)
        .group_by(User.username)
    )
    manager_stats = []
    for uname, cnt, ppl in manager_rows:
        manager_stats.append({
            "manager": uname,
            "count": cnt,
            "people": ppl,
        })

    coord_rows = await session.execute(
        select(
            Passenger.coordinator,
            func.count(Passenger.id),
            func.coalesce(func.sum(Passenger.people_count), 0),
        ).group_by(Passenger.coordinator)
    )
    coordinator_stats = []
    for coord, cnt, ppl in coord_rows:
        coordinator_stats.append({
            "coordinator": coord.value if coord else None,
            "count": cnt,
            "people": ppl,
        })

    return {
        "destinations": destination_stats,
        "destination_details": destination_detail_stats,
        "managers": manager_stats,
        "coordinators": coordinator_stats,
    }


@router.post("/users")
async def create_user(
    telegram_id: int = Query(...),
    username: str = Query(...),
    role: str = Query(...),
    admin_telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Create new user (admin only)."""
    await verify_admin(admin_telegram_id, session)
    
    # Проверяем, не существует ли уже пользователь
    existing_user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )
    if existing_user:
        raise HTTPException(status_code=400, detail="User with this telegram_id already exists")
    
    # Проверяем валидность роли
    try:
        user_role = UserRole(role)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid role: {role}")
    
    # Создаем пользователя
    new_user = User(
        telegram_id=telegram_id,
        username=username,
        role=user_role,
    )
    session.add(new_user)
    await session.commit()
    await session.refresh(new_user)
    
    return {
        "id": new_user.id,
        "telegram_id": new_user.telegram_id,
        "username": new_user.username,
        "role": new_user.role.value,
        "created_at": new_user.created_at.isoformat(),
    }


@router.patch("/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    new_role: str = Query(...),
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Update user role (admin only)."""
    admin_user = await verify_admin(telegram_id, session)
    
    # Проверяем, что пытаются изменить не владельца
    target_user = await session.scalar(select(User).where(User.id == user_id))
    if target_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    if target_user.role == UserRole.OWNER and admin_user.role != UserRole.OWNER:
        raise HTTPException(status_code=403, detail="Cannot modify owner role")
    
    # Проверяем валидность роли
    try:
        role = UserRole(new_role)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid role: {new_role}")
    
    target_user.role = role
    await session.commit()
    await session.refresh(target_user)
    
    return {
        "id": target_user.id,
        "telegram_id": target_user.telegram_id,
        "username": target_user.username,
        "role": target_user.role.value,
    }


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Delete user (admin only)."""
    admin_user = await verify_admin(telegram_id, session)
    
    target_user = await session.scalar(select(User).where(User.id == user_id))
    if target_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Нельзя удалить владельца
    if target_user.role == UserRole.OWNER:
        raise HTTPException(status_code=403, detail="Cannot delete owner")
    
    # Нельзя удалить себя
    if target_user.id == admin_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    
    await session.delete(target_user)
    await session.commit()
    
    return {"status": "success", "message": f"User {target_user.username} deleted"}


@router.get("/passengers")
async def list_all_passengers(
    telegram_id: int = Query(...),
    transport_type: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    manager_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Get list of all passengers with pagination and filters (admin only)."""
    await verify_admin(telegram_id, session)
    
    # Базовый запрос
    query = select(Passenger)
    count_query = select(func.count(Passenger.id))
    
    # Фильтр по типу транспорта
    if transport_type:
        try:
            transport_enum = TransportType(transport_type)
            query = query.where(Passenger.transport_type == transport_enum)
            count_query = count_query.where(Passenger.transport_type == transport_enum)
        except ValueError:
            pass  # Игнорируем неверный тип
    
    # Фильтр по дате прибытия
    if start_date:
        query = query.where(Passenger.arrival_date >= start_date)
        count_query = count_query.where(Passenger.arrival_date >= start_date)
    if end_date:
        query = query.where(Passenger.arrival_date <= end_date)
        count_query = count_query.where(Passenger.arrival_date <= end_date)
    
    # Фильтр по менеджеру
    if manager_id:
        query = query.where(Passenger.manager_id == manager_id)
        count_query = count_query.where(Passenger.manager_id == manager_id)
    
    # Поиск по ФИО
    if search:
        search_term = f"%{search.lower()}%"
        query = query.where(
            or_(
                Passenger.last_name.ilike(search_term),
                Passenger.first_name.ilike(search_term),
                Passenger.patronymic.ilike(search_term),
            )
        )
        count_query = count_query.where(
            or_(
                Passenger.last_name.ilike(search_term),
                Passenger.first_name.ilike(search_term),
                Passenger.patronymic.ilike(search_term),
            )
        )
    
    total_count = await session.scalar(count_query) or 0
    
    # Получаем пассажиров с пагинацией и предзагружаем связанные данные
    query = (
        query.options(
            selectinload(Passenger.manager),
            selectinload(Passenger.greeter),
        )
        .order_by(Passenger.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(query)
    passengers = result.scalars().all()
    
    # Загружаем связанные данные
    passengers_data = []
    for passenger in passengers:
        full_name_parts = [passenger.last_name, passenger.first_name]
        if passenger.patronymic:
            full_name_parts.append(passenger.patronymic)
        full_name = " ".join(full_name_parts)
        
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
        
        passengers_data.append({
            "id": passenger.id,
            "full_name": full_name,
            "last_name": passenger.last_name,
            "first_name": passenger.first_name,
            "patronymic": passenger.patronymic,
            "phone_number": passenger.phone_number,
            "passport_photos": passenger.passport_photos or [],
            "ticket_files": passenger.ticket_files or [],
            "people_count": passenger.people_count,
            "transport": transport_info,
            "transport_type": passenger.transport_type.value,
            "arrival_date": passenger.arrival_date.isoformat(),
            "arrival_time": passenger.arrival_time.strftime("%H:%M"),
            "coordinator": passenger.coordinator.value if passenger.coordinator else None,
            "destination": passenger.destination.value if passenger.destination else None,
            "destination_detail": passenger.destination_detail.value if passenger.destination_detail else None,
            "is_met": passenger.is_met,
            "met_at": passenger.met_at.isoformat() if passenger.met_at else None,
            "manager_username": passenger.manager.username if passenger.manager else None,
            "greeter_username": passenger.greeter.username if passenger.greeter else None,
            "created_at": passenger.created_at.isoformat(),
        })
    
    return {
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "passengers": passengers_data,
    }


@router.get("/statistics")
async def get_statistics(
    telegram_id: int = Query(...),
    period: Optional[str] = Query(None),  # day, week, month, year, all
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Get statistics (admin only)."""
    await verify_admin(telegram_id, session)
    
    # Вычисляем даты на основе периода, если указан
    if period and period != "all":
        from datetime import datetime, timedelta
        today = datetime.now().date()
        
        if period == "day":
            start_date = today
            end_date = today
        elif period == "week":
            # Неделя: последние 7 дней
            start_date = today - timedelta(days=6)
            end_date = today
        elif period == "month":
            # Месяц: текущий месяц
            start_date = today.replace(day=1)
            end_date = today
        elif period == "year":
            # Год: текущий год (весь год, не только до сегодня)
            start_date = today.replace(month=1, day=1)
            # Используем последний день года, а не сегодня
            end_date = today.replace(month=12, day=31)
    
    # Базовые условия для фильтрации
    conditions = []
    if start_date:
        conditions.append(Passenger.arrival_date >= start_date)
    if end_date:
        conditions.append(Passenger.arrival_date <= end_date)
    
    # Общее количество пассажиров
    total_query = select(func.count(Passenger.id))
    if conditions:
        for condition in conditions:
            total_query = total_query.where(condition)
    total_count = await session.scalar(total_query) or 0
    
    # Встреченные
    met_query = select(func.count(Passenger.id)).where(Passenger.is_met == True)  # noqa: E712
    if conditions:
        for condition in conditions:
            met_query = met_query.where(condition)
    met_count = await session.scalar(met_query) or 0
    
    # Не встреченные
    not_met_query = select(func.count(Passenger.id)).where(Passenger.is_met == False)  # noqa: E712
    if conditions:
        for condition in conditions:
            not_met_query = not_met_query.where(condition)
    not_met_count = await session.scalar(not_met_query) or 0
    
    # По типам транспорта
    plane_query = select(func.count(Passenger.id)).where(Passenger.transport_type == TransportType.PLANE)
    if conditions:
        for condition in conditions:
            plane_query = plane_query.where(condition)
    plane_count = await session.scalar(plane_query) or 0
    
    train_query = select(func.count(Passenger.id)).where(Passenger.transport_type == TransportType.TRAIN)
    if conditions:
        for condition in conditions:
            train_query = train_query.where(condition)
    train_count = await session.scalar(train_query) or 0
    
    # Количество пользователей
    users_count = await session.scalar(select(func.count(User.id))) or 0
    managers_count = await session.scalar(
        select(func.count(User.id)).where(User.role == UserRole.MANAGER)
    ) or 0
    greeters_count = await session.scalar(
        select(func.count(User.id)).where(User.role == UserRole.GREETER)
    ) or 0
    
    # Статистика по менеджерам
    managers_stats = []
    if conditions:
        # Получаем всех менеджеров
        managers_result = await session.execute(
            select(User).where(User.role == UserRole.MANAGER)
        )
        managers_list = managers_result.scalars().all()
        
        for manager in managers_list:
            # Считаем пассажиров, созданных этим менеджером за период
            manager_query = select(func.count(Passenger.id)).where(
                Passenger.manager_id == manager.id
            )
            for condition in conditions:
                manager_query = manager_query.where(condition)
            manager_count = await session.scalar(manager_query) or 0
            
            if manager_count > 0:
                managers_stats.append({
                    "id": manager.id,
                    "username": manager.username or f"ID {manager.telegram_id}",
                    "telegram_id": manager.telegram_id,
                    "count": manager_count,
                })
    
    return {
        "passengers": {
            "total": total_count,
            "met": met_count,
            "not_met": not_met_count,
            "by_transport": {
                "plane": plane_count,
                "train": train_count,
            },
        },
        "users": {
            "total": users_count,
            "managers": managers_count,
            "greeters": greeters_count,
        },
        "managers_stats": managers_stats,
    }


@router.post("/generate-print-form")
async def generate_print_form(
    background_tasks: BackgroundTasks,
    target_date: date = Query(...),
    telegram_id: int = Query(...),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    """Generate DOCX print form for passengers on specific date (admin only)."""
    await verify_admin(telegram_id, session)
    
    # Получаем всех пассажиров на указанную дату
    result = await session.execute(
        select(Passenger)
        .options(
            selectinload(Passenger.manager),
        )
        .where(Passenger.arrival_date == target_date)
        .order_by(Passenger.arrival_time, Passenger.last_name, Passenger.first_name)
    )
    passengers = result.scalars().all()
    
    if not passengers:
        raise HTTPException(status_code=404, detail=f"Нет пассажиров на дату {target_date}")
    
    # Получаем токен бота
    from app.db.config.env.telegram import TelegramConfig
    telegram_config = TelegramConfig()
    bot_token = telegram_config.bot_token.get_secret_value()
    
    # Генерируем DOCX в фоне
    background_tasks.add_task(
        _generate_and_send_docx,
        passengers=passengers,
        target_date=target_date,
        telegram_id=telegram_id,
        bot_token=bot_token,
    )
    
    return {
        "status": "queued",
        "message": f"Печатная форма формируется. Вы получите её в Telegram в течение нескольких минут.",
        "passengers_count": len(passengers),
    }


async def _generate_and_send_docx(
    passengers: list,
    target_date: date,
    telegram_id: int,
    bot_token: str,
) -> None:
    """Generate DOCX file and send it via Telegram (background task)."""
    try:
        from docx import Document
        from pathlib import Path
        from datetime import datetime
        from aiogram import Bot
        from aiogram.enums.parse_mode import ParseMode
        from aiogram.types import FSInputFile
        from aiogram.client.session.aiohttp import AiohttpSession
        from aiohttp import ClientTimeout
        
        # Проверяем наличие шаблона
        template_path = Path("static/templates/passenger_list_template.docx")
        
        if template_path.exists():
            # Используем шаблон
            logger.info(f"Using template: {template_path}")
            doc = Document(str(template_path))
            
            # Ищем место для вставки данных (можно добавить закладки или заменить плейсхолдеры)
            # Пока просто добавляем список в конец документа
            doc.add_paragraph()  # Пустая строка
            doc.add_heading(f'Список пассажиров на {target_date.strftime("%d.%m.%Y")}', level=1)
        else:
            # Создаем документ с нуля
            logger.info("Template not found, creating document from scratch")
            doc = Document()
            
            # Добавляем заголовок
            title = doc.add_heading(f'Список пассажиров на {target_date.strftime("%d.%m.%Y")}', 0)
            title.alignment = 1  # Центрирование
        
        # Добавляем список пассажиров
        for idx, passenger in enumerate(passengers, start=1):
            # Формируем ФИО
            full_name_parts = [passenger.last_name, passenger.first_name]
            if passenger.patronymic:
                full_name_parts.append(passenger.patronymic)
            full_name = " ".join(full_name_parts)
            
            # Добавляем пункт списка
            p = doc.add_paragraph(f'{idx}. {full_name}', style='List Number')
        
        # Сохраняем файл
        temp_dir = Path("static/temp")
        temp_dir.mkdir(parents=True, exist_ok=True)
        
        filename = f"passengers_{target_date.strftime('%Y%m%d')}_{int(datetime.now().timestamp())}.docx"
        file_path = temp_dir / filename
        
        doc.save(str(file_path))
        
        logger.info(f"DOCX file generated: {file_path}")
        
        # Отправляем файл через Telegram
        timeout = ClientTimeout(total=600, connect=60)
        session = AiohttpSession(timeout=timeout)
        
        # В aiogram 3.2.0 DefaultBotProperties может отсутствовать
        try:
            from aiogram.client.default import DefaultBotProperties
            bot = Bot(
                token=bot_token,
                session=session,
                default=DefaultBotProperties(
                    parse_mode=ParseMode.HTML,
                    link_preview_is_disabled=True,
                ),
            )
        except ImportError:
            # Для старых версий aiogram 3.2.0 используем параметры напрямую
            bot = Bot(
                token=bot_token,
                session=session,
                parse_mode=ParseMode.HTML,
            )
        
        file_input = FSInputFile(path=str(file_path), filename=filename)
        
        await bot.send_document(
            chat_id=telegram_id,
            document=file_input,
            caption=f"📄 Печатная форма списка пассажиров на {target_date.strftime('%d.%m.%Y')}\nВсего пассажиров: {len(passengers)}",
            request_timeout=600,
        )
        
        logger.info(f"Print form sent successfully to {telegram_id}")
        
        # Удаляем временный файл
        try:
            file_path.unlink()
        except Exception as e:
            logger.warning(f"Failed to delete temp file {file_path}: {e}")
        
        await bot.session.close()
        
    except Exception as e:
        logger.error(f"Failed to generate and send DOCX: {e}", exc_info=True)

