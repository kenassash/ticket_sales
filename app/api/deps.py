from typing import AsyncGenerator
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.models import User
from app.db.config.env import PostgresConfig
from app.db.session import create_session_pool


# Build a single session pool for the API using shared factory
_pg = PostgresConfig()
_session_pool = create_session_pool(url=_pg.build_url())


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    async with _session_pool() as session:
        yield session


async def get_user_async(telegram_id: int, db: AsyncSession) -> User:
    result = await db.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalars().first()
    if user:
        return user
    
    # Если пользователь не найден, создаем его (для гостей с веб-сайта)
    # Проверяем, является ли telegram_id отрицательным (гости используют отрицательные ID)
    is_guest_user = telegram_id < 0
    
    if is_guest_user:
        # Создаем гостевого пользователя
        user = User(
            telegram_id=telegram_id,
            username='guest',
            first_name='Гость',
            last_name=''
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user
    else:
        # Для реальных telegram_id, которых нет в базе - ошибка
        raise HTTPException(status_code=404, detail="User not found. Please open through Telegram bot.")


