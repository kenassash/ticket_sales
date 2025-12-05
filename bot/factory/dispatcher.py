from aiogram import Dispatcher
from app.db.config.env import AppConfig
from app.db.session import create_session_pool

from bot.telegram.handlers import handlers_router



def _setup_outer_middleware(dp: Dispatcher) -> None:
    """Настройка внешних middleware (обрабатывают все типы обновлений)"""
    # Здесь можно добавить middleware, которые обрабатывают все типы обновлений
    # Например, логирование, метрики, общие проверки
    pass


def _setup_inner_middleware(dp: Dispatcher, session_pool) -> None:
    """Настройка внутренних middleware (обрабатывают конкретные типы обновлений)"""
    # Middleware для проверки рабочего времени
    pass



async def create_dispatcher(config: AppConfig) -> Dispatcher:
    """Create dispatcher with routers, middlewares."""
    session_pool = create_session_pool(
        url=config.postgres.build_url(),
    )
    
    dp = Dispatcher(
        config=config,
        # storage=RedisStorage(
        #     redis=await create_redis(config),
        #     key_builder=DefaultKeyBuilder(
        #         with_destiny=True,
        #     ),
        # ),
        session_pool=session_pool,
    )

    # Настройка middleware
    _setup_outer_middleware(dp)
    _setup_inner_middleware(dp, session_pool)

    dp.include_routers(
        handlers_router
    )

    return dp