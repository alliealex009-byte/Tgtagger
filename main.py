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

# Strong references to fire-and-forget tasks; asyncio only holds weak ones.
background_tasks = set()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s - [%(filename)s:%(lineno)d]'
)

logger = logging.getLogger("userbot")

print("Starting Userbot...")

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
        app = Client(
            "main_bot",
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            in_memory=True,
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

    try:
        # Start bot client if it was created. A bot failure (e.g. FLOOD_WAIT
        # on auth.ImportBotAuthorization) must NOT take down the userbot — the
        # bot client only powers inline/special-group features. Only a client
        # that actually connected goes into apps["app"]: tools._BotProxy falls
        # back to the userbot when it's absent, but a dead client parked there
        # would defeat that fallback and raise ConnectionError instead.
        if app is not None:
            try:
                await app.start()
                apps["app"] = app
                print(f"Bot started successfully!")
                print(f"Bot logged in as: {app.me.first_name} (@{app.me.username})")
            except Exception as e:
                print(f"Bot client failed to start (continuing without it): {e}")

        # Start userbot client. Unlike the bot above, this client is the whole
        # point of the process, so a failure here has to end it: exit non-zero
        # rather than fall through to idle(). Idling with zero handlers looks
        # perfectly healthy from outside -- the process is up and never exits --
        # so compose's `restart: unless-stopped` never fires and the userbot
        # stays silently down until somebody notices by hand.
        if userbot is not None:
            try:
                await userbot.start()
                print(f"Primary Userbot started successfully!")
                print(f"Primary Userbot logged in as: {userbot.me.first_name} (@{userbot.me.username})")
                clients[userbot.me.id] = userbot
                user_data = user_sessions.find_one({"user_id": userbot.me.id})
                if user_data and "sudoers" in user_data:
                    SUDO[userbot.me.id] = user_data["sudoers"]
            except Exception as e:
                print(f"Primary userbot failed to start: {e}")

        # Start all multi-user accounts saved in MongoDB
        from utils.multi_user import get_all_active_accounts, start_userbot_session
        saved_accounts = get_all_active_accounts()
        print(f"Loading {len(saved_accounts)} saved userbot account(s) from database...")
        for acc in saved_accounts:
            await start_userbot_session(acc["user_id"], acc["session_string"])

        # Bring the voice-call client up here, alongside the pyrogram client it
        # wraps, instead of on the first .play. PyTgCalls.start() checks the
        # environment (ffmpeg, the ntgcalls native binding), installs its own
        # mtproto update handler on this client and resolves our own peer -- work
        # that has no business happening inside a command handler, where its
        # latency lands on the user and a missing dependency shows up as a failed
        # .play instead of a failed startup.
        #
        # config.songs_client is what the music commands read; nothing under
        # userbot/ ever builds a call client. py-tgcalls invokes a handler as
        # (call_py, update) and PyTgCalls exposes the pyrogram client it wraps as
        # `mtproto_client`, so the callbacks need nothing bound in.
        #
        # Not fatal: everything except music works without it, so a failure here
        # is a warning and the music commands say so when used.
        if userbot is not None and userbot.is_connected:
            try:
                call_py = PyTgCalls(userbot)
                call_py.add_handler(stream_end_handler, STREAM_END_FILTER)
                call_py.add_handler(call_gone_handler, CALL_GONE_FILTER)
                await call_py.start()
                songs_client[userbot.me.id] = call_py
                queues[f"dic_{userbot.me.id}"] = {}
                active[userbot.me.id] = []
                print("Voice call client started successfully!")
            except Exception as e:
                print(f"Voice call client failed to start (music commands will be unavailable): {e}")

            loaded_extra_plugins.extend(load_extra_plugins(userbot, EXTRA_PLUGINS_DIR))
            if loaded_extra_plugins:
                print(f"Loaded {len(loaded_extra_plugins)} extra plugin(s): {', '.join(loaded_extra_plugins)}")

        # Build the WordSeek solver in a worker thread now, so no message
        # handler has to. It indexes the whole word list (~0.3s of CPU), and it
        # used to be built lazily inside auto_play_handler -- which runs for
        # every outgoing group message -- stalling the event loop there.
        # Referenced so the task is not garbage collected mid-flight.
        warmup_task = asyncio.create_task(warm_solver())
        background_tasks.add(warmup_task)
        warmup_task.add_done_callback(background_tasks.discard)

    except Exception as e:
        # Reached only for the bookkeeping after a successful start (sudo list,
        # extra plugins). Those are not worth refusing to run over -- the client
        # is connected and its handlers are registered. SystemExit is a
        # BaseException, so a failed start above passes straight through.
        print(f"Error after starting clients: {e}")
    await idle()

if __name__ == "__main__":
    asyncio.run(main())