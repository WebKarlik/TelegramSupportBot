"""Запуск: python -m bot"""
import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from aiohttp import web

from .config import Config, ConfigError, load_config
from .database import Database
from .handlers import create_router
from .ratelimit import RateLimiter
from .service import SupportService
from .web import create_app

log = logging.getLogger("bot")


async def connect_to_telegram(bot: Bot) -> None:
    while True:
        try:
            # Если раньше у бота был webhook, long polling с ним не заработает.
            await bot.delete_webhook()
            return
        except TelegramNetworkError as error:
            log.warning("Нет связи с Telegram, повтор через 5 секунд: %s", error.message)
            await asyncio.sleep(5)


async def run(config: Config) -> None:
    db = Database(config.db_path, config.timezone)
    async with Bot(config.bot_token) as bot:
        await db.connect()
        try:
            await connect_to_telegram(bot)
            service = SupportService(bot, db, config)
            await service.start()

            runner = None
            if config.webapp_url:
                runner = web.AppRunner(create_app(service), access_log=None)
                await runner.setup()
                await web.TCPSite(runner, config.web_host, config.web_port).start()
                log.info("Панель: %s (порт %s)", config.webapp_url, config.web_port)
            try:
                dispatcher = Dispatcher(
                    service=service,
                    limiter=RateLimiter(config.rate_limit_messages, config.rate_limit_window),
                )
                dispatcher.include_router(create_router())
                await dispatcher.start_polling(bot)
            finally:
                if runner:
                    await runner.cleanup()
        finally:
            await db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(run(load_config()))
    except ConfigError as error:
        sys.exit(f"Ошибка в настройках: {error}")
    except (TokenValidationError, TelegramUnauthorizedError):
        sys.exit("Ошибка в настройках: неверный BOT_TOKEN — проверьте его в @BotFather")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
