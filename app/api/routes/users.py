"""User-related API routes."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_async_session
from app.db.enums import UserRole
from app.db.models import User

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/greeters")
async def list_greeters(
    session: AsyncSession = Depends(get_async_session),
) -> list[dict[str, str | int | None]]:
    """Return list of greeters for Mini App dropdown."""
    result = await session.execute(
        select(User).where(User.role == UserRole.GREETER).order_by(User.username)
    )
    greeters = result.scalars().all()
    return [
        {
            "id": user.id,
            "telegram_id": user.telegram_id,
            "username": user.username,
        }
        for user in greeters
    ]



