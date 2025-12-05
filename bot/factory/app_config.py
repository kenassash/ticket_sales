from app.db.config.env import (
    AppConfig,
    TelegramConfig,
    PostgresConfig,
    # RedisConfig,
)


def create_app_config() -> AppConfig:
    return AppConfig(
        telegram=TelegramConfig(),
        postgres=PostgresConfig(),
        # redis=RedisConfig(),
    )
