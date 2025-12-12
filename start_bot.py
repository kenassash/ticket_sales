import asyncio
import logging
import sys

from bot.utils import configure_logging

from bot.factory import create_app_config, create_bot, create_dispatcher

logger = logging.getLogger(__name__)


async def main() -> None:
    configure_logging()
    config = create_app_config()

    bot = create_bot(config)
    dp = await create_dispatcher(config)

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("Webhook deleted, starting polling...")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    except Exception as e:
        logger.error(f"Error in bot polling: {e}", exc_info=True)
        raise
    finally:
        # Закрываем сессию бота при завершении
        try:
            await bot.session.close()
        except Exception as e:
            logger.error(f"Error closing bot session: {e}", exc_info=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n🛑 Получен сигнал остановки. Завершение работы бота...")
    except Exception as e:
        logger.error(f"Критическая ошибка при запуске бота: {e}", exc_info=True)
        sys.exit(1)



