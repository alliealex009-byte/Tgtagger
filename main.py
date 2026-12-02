import asyncio
import logging

from pyrogram import Client, idle

from bot.handlers import register_bot_handlers
from bot.owner import register_owner_handlers
from config import API_HASH, API_ID, BOT_TOKEN
from database.mongo import init_db
from userbot.manager import UserbotManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    logger.info("Initializing MongoDB indexes...")
    await init_db()

    manager = UserbotManager()

    bot = Client(
        name="tagall_control_bot",
        api_id=API_ID,
        api_hash=API_HASH,
        bot_token=BOT_TOKEN,
        in_memory=True,
    )
    register_owner_handlers(bot, manager)
    register_bot_handlers(bot, manager)

    await bot.start()
    logger.info("Control bot started.")

    await manager.start_all_from_db()
    logger.info("All active userbots loaded. Running...")

    await idle()

    logger.info("Shutting down...")
    await manager.stop_all()
    await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())
