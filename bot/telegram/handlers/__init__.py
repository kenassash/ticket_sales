from aiogram import Router

from .callback import router as callback_router
from .drivers import driver_router
from .message import router as message_router
from .user_group import user_group_router
from .admin import admin as admin_router

handlers_router = Router()
handlers_router.include_routers(
    callback_router,
    driver_router,
    message_router,
    user_group_router,
    admin_router
)
