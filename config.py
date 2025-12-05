import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "your_bot_token_here")
WEB_APP_URL = os.getenv("WEB_APP_URL", "")
WEB_APP_PORT = int(os.getenv("WEB_APP_PORT", "8080"))

# Database
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "shop_bot")
DB_USER = os.getenv("DB_USER", "shop_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "your_password")

# Admin
ADMIN_USER_ID = int(os.getenv("ADMIN_USER_ID", "123456789"))

# Telegram Payments
PROVIDER_TOKEN = os.getenv("PROVIDER_TOKEN", "")
PROVIDER_CURRENCY = os.getenv("PROVIDER_CURRENCY", "RUB")