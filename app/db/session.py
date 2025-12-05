from typing import TypeAlias

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)

SessionPool: TypeAlias = async_sessionmaker[AsyncSession]


def create_engine(url: str | URL, echo: bool) -> AsyncEngine:
    # Robust defaults to avoid mid-operation disconnects
    return create_async_engine(
        url=url,
        echo=echo,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
        connect_args={
            "timeout": 10,
        },
    )


def create_session_pool(*, url: URL, echo: bool = False) -> SessionPool:
    """Create session pool."""
    engine = create_engine(url, echo)
    return async_sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
        autocommit=False,
    )
