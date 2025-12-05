import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from starlette.staticfiles import StaticFiles

from app.api.deps import _session_pool, get_async_session
from app.api.routes.admin import router as admin_router
from app.api.routes.passengers import router as passengers_router
from app.api.routes.users import router as users_router
from app.db.config.env.telegram import TelegramConfig
from app.db.models import Passenger
from app.services.reminder_scheduler import (
    check_and_schedule_reminders,
    check_upcoming_passengers,
    get_scheduler,
    scheduler as global_scheduler,
)
from config import WEB_APP_PORT
import uvicorn

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler for startup and shutdown."""
    # Startup
    scheduler = get_scheduler()
    logger.info("Reminder scheduler initialized")
    
    # Автоматически перепланируем напоминания для всех не встреченных пассажиров при старте
    try:
        telegram_config = TelegramConfig()
        bot_token = telegram_config.bot_token.get_secret_value()
        
        async with _session_pool() as session:
            # Получаем всех не встреченных пассажиров
            result = await session.execute(
                select(Passenger).where(Passenger.is_met == False)  # noqa: E712
            )
            passengers = result.scalars().all()
            
            logger.info(f"Checking reminders for {len(passengers)} unmet passengers on startup")
            
            scheduled_count = 0
            skipped_count = 0
            for passenger in passengers:
                try:
                    # Проверяем, нужно ли планировать напоминания
                    # Планируем только те, которые еще не отправлены
                    await check_and_schedule_reminders(
                        passenger_id=passenger.id,
                        arrival_date=passenger.arrival_date,
                        arrival_time=passenger.arrival_time,
                        bot_token=bot_token,
                        session_pool=_session_pool,
                    )
                    scheduled_count += 1
                except Exception as e:
                    logger.error(f"Failed to check reminders for passenger {passenger.id}: {e}")
                    skipped_count += 1
            
            logger.info(f"Checked reminders for {scheduled_count} passengers, skipped {skipped_count} on startup")
        
        # Планируем периодическую проверку каждые 15 минут для пассажиров с близким временем прибытия
        # Интервал 15 минут оптимален: напоминания планируются заранее (за 3 дня, 1 день, 1 час),
        # поэтому нет необходимости проверять каждые 5 минут. Это снижает нагрузку на БД.
        scheduler.add_job(
            check_upcoming_passengers,
            trigger=IntervalTrigger(minutes=15),
            args=[bot_token, _session_pool],
            id="periodic_reminder_check",
            replace_existing=True,
        )
        logger.info("Scheduled periodic reminder check every 15 minutes")
    except Exception as e:
        logger.error(f"Failed to reschedule reminders on startup: {e}", exc_info=True)
    
    yield
    
    # Shutdown
    if global_scheduler:
        global_scheduler.shutdown()
        logger.info("Reminder scheduler shut down")


app = FastAPI(title="Vape Shop", lifespan=lifespan)
templates = Jinja2Templates(directory="templates")

# Раздача статических файлов
# app.mount("/static", StaticFiles(directory="/var/www/vape_shop/static"), name="static")
app.mount("/static", StaticFiles(directory="static"), name="static")

# API routers
app.include_router(passengers_router)
app.include_router(users_router)
app.include_router(admin_router)




# Добавляем middleware
#app.add_middleware(WorkingHoursMiddleware)


"""
Use async deps only.
"""

@app.get("/", response_class=HTMLResponse)
async def root():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/shop", response_class=HTMLResponse)
async def shop():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/greeter", response_class=HTMLResponse)
async def greeter_page():
    """Page for greeters to view and mark passengers as met."""
    with open("static/greeter.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/manager", response_class=HTMLResponse)
async def manager_page():
    """Page for managers to view and edit passengers."""
    with open("static/manager.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/static/uploads/{filename}")
async def download_ticket(filename: str):
    """Download ticket file with proper headers for mobile."""
    file_path = Path("static/uploads") / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    # Определяем MIME тип по расширению
    ext = file_path.suffix.lower()
    mime_types = {
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.png': 'image/png',
        '.pdf': 'application/pdf',
    }
    media_type = mime_types.get(ext, 'application/octet-stream')
    
    # Читаем файл
    with open(file_path, 'rb') as f:
        content = f.read()
    
    # Возвращаем с заголовками для скачивания
    headers = {
        'Content-Disposition': f'attachment; filename="{filename}"',
        'Content-Type': media_type,
    }
    
    return Response(content=content, headers=headers, media_type=media_type)

@app.get("/admin", response_class=HTMLResponse)
async def admin_page():
    """Admin panel page."""
    with open("static/admin.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

# app.include_router(products_router)
# app.include_router(cart_router)
# app.include_router(orders_router)
# app.include_router(admin_router)

if __name__ == "__main__":
    # Allow supervisor to disable reload to avoid spawning a child reloader process
    reload_env = os.getenv("UVICORN_RELOAD", "1")
    reload_enabled = reload_env not in {"0", "false", "False"}
    uvicorn.run("web_app:app", host="127.0.0.1", port=WEB_APP_PORT, reload=reload_enabled)
