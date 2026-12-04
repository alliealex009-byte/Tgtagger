import os
import asyncio
import logging
import sys

from pyrogram import Client, idle
from convopyro import Conversation
from pytgcalls import PyTgCalls
from config import *
# The voice-call callbacks and their filters live in tools, not in the music
# plugin: pyrogram loads everything under userbot/ itself, so importing a plugin
# module here would load a second copy of it under a different name and split
# its module-level state in two.
from tools import (
    CALL_GONE_FILTER,
    STREAM_END_FILTER,
    call_gone_handler,
    stream_end_handler,
)
from plugin_loader import load_extra_plugins
from userbot.game_solver import warm_solver
from bot.ui import prepare_welcome_image
from utils.multi_user import get_all_active_accounts, get_user_account, start_userbot_session

# Strong references to fire-and-forget tasks; asyncio only holds weak ones.
background_tasks = set()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s - [%(filename)s:%(lineno)d]'
)

logger = logging.getLogger("userbot")

print("Starting Userbot...")

def _run_in_background(coro):
    task = asyncio.create_task(coro)
    background_tasks.add(task)
    task.add_done_callback(_background_done)


def _background_done(task):
    background_tasks.discard(task)
    if not task.cancelled() and task.exception():
        logger.error("Background startup task failed", exc_info=task.exception())


async def start_saved_accounts(parallel=5):
    """Log in the accounts saved in the database, a few at a time."""
    saved = await asyncio.to_thread(get_all_active_accounts)
    print(f"Loading {len(saved)} saved userbot account(s) from database...")
    limit = asyncio.Semaphore(parallel)

    async def start_one(acc):
        async with limit:
            # The user may have logged out while waiting for a slot.
            current = await asyncio.to_thread(get_user_account, acc["user_id"])
            if current and current.get("is_active"):
                await start_userbot_session(acc["user_id"], current["session_string"])

    results = await asyncio.gather(*(start_one(a) for a in saved), return_exceptions=True)
    for acc, result in zip(saved, results):
        if isinstance(result, Exception):
            logger.error("Saved account %s failed to start: %s", acc["user_id"], result)


async def start_voice_and_plugins(userbot):
    """Voice-call client and extra plugins for the primary account.

    Not fatal: everything except music works without the call client, so a
    failure here is a warning and the music commands say so when used.
    config.songs_client is what the music commands read.
    """
    try:
        call_py = PyTgCalls(userbot)
        call_py.add_handler(stream_end_handler, STREAM_END_FILTER)
        call_py.add_handler(call_gone_handler, CALL_GONE_FILTER)
        # Seeded first: the commands may run as soon as the client is listed.
        queues[f"dic_{userbot.me.id}"] = {}
        active[userbot.me.id] = []
        await call_py.start()
        songs_client[userbot.me.id] = call_py
        print("Voice call client started successfully!")
    except Exception as e:
        print(f"Voice call client failed to start (music commands will be unavailable): {e}")

    loaded_extra_plugins.extend(load_extra_plugins(userbot, EXTRA_PLUGINS_DIR))
    if loaded_extra_plugins:
        print(f"Loaded {len(loaded_extra_plugins)} extra plugin(s): {', '.join(loaded_extra_plugins)}")


async def main():
    # Get session string from environment, or prompt when a human is attached.
    # `input()` unconditionally was a trap under Docker or a service manager:
    # stdin is not a tty there, and the os.execv restarts in userbot/update.py
    # and bot/botcmds.py re-enter this line, where a prompt either raises
    # EOFError or blocks forever on a pipe. Say what is missing instead.
    session_string = SESSION_STR.strip() if SESSION_STR else ""

    # Initialize bot client with bot-specific plugins only. The bot is optional —
    # it only powers inline/special-group features. Skip it entirely when no
    # BOT_TOKEN is configured so nothing registers a dead client in apps["app"].
    app = None
    if BOT_TOKEN:
        # The session is kept on disk (one per bot id): logging the token in
        # again on every start is slow and soon earns a FLOOD_WAIT.
        app = Client(
            f"main_bot_{BOT_TOKEN.split(':', 1)[0]}",
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            sleep_threshold=30,
            plugins=dict(root="bot")
        )

        # Initialize conversation for the bot
        Conversation(app)

    # Initialize primary userbot client if SESSION_STR is provided in .env
    userbot = None
    if session_string:
        userbot = Client(
            "userbot_session",
            api_id=API_ID,
            api_hash=API_HASH,
            session_string=session_string,
            plugins=dict(root="userbot")
        )
        Conversation(userbot)

    # The two clients log in side by side. A bot failure (e.g. FLOOD_WAIT on
    # auth.ImportBotAuthorization) must NOT take down the userbot. Only a client
    # that actually connected goes into apps["app"]: tools._BotProxy falls back
    # to the userbot when it's absent.
    async def start_bot():
        if app is None:
            return
        try:
            await prepare_welcome_image()
            await app.start()
            apps["app"] = app
            print("Bot started successfully!")
            print(f"Bot logged in as: {app.me.first_name} (@{app.me.username})")
        except Exception as e:
            print(f"Bot client failed to start (continuing without it): {e}")

    async def start_primary():
        if userbot is None:
            return
        try:
            await userbot.start()
            print("Primary Userbot started successfully!")
            print(f"Primary Userbot logged in as: {userbot.me.first_name} (@{userbot.me.username})")
            clients[userbot.me.id] = userbot
            user_data = user_sessions.find_one({"user_id": userbot.me.id})
            if user_data and "sudoers" in user_data:
                SUDO[userbot.me.id] = user_data["sudoers"]
        except Exception as e:
            print(f"Primary userbot failed to start: {e}")

    await asyncio.gather(start_bot(), start_primary())

    # Everything below is slow and nothing above depends on it, so it runs in
    # the background while the bot is already answering.
    _run_in_background(start_saved_accounts())
    if userbot is not None and userbot.is_connected:
        _run_in_background(start_voice_and_plugins(userbot))
    _run_in_background(warm_solver())
    await idle()

if __name__ == "__main__":
    asyncio.run(main())