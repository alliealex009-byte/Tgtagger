import logging
from typing import Dict

from pyrogram import Client
from pyrogram.errors import AuthKeyUnregistered, SessionRevoked, UserDeactivated

from config import API_ID, API_HASH
from database.mongo import get_all_active_sessions, deactivate_user_session
from userbot.tagall import register_tagall_handlers, ACTIVE_TAGALL_TASKS

logger = logging.getLogger(__name__)


class UserbotManager:
    def __init__(self) -> None:
        self.clients: Dict[int, Client] = {}

    async def start_all_from_db(self) -> None:
        sessions = await get_all_active_sessions()
        logger.info(f"Found {len(sessions)} active userbot session(s) in MongoDB.")
        for doc in sessions:
            user_id = doc["user_id"]
            session_string = doc["session_string"]
            await self.start_userbot(user_id, session_string)

    async def start_userbot(self, user_id: int, session_string: str) -> bool:
        await self.stop_userbot(user_id)

        app = Client(
            name=f"userbot_{user_id}",
            api_id=API_ID,
            api_hash=API_HASH,
            session_string=session_string,
            in_memory=True,
        )
        register_tagall_handlers(app, owner_user_id=user_id)

        try:
            await app.start()
            me = await app.get_me()
            self.clients[user_id] = app
            logger.info(f"Started userbot for user {user_id} (@{me.username or me.first_name})")
            return True
        except (AuthKeyUnregistered, SessionRevoked, UserDeactivated) as e:
            logger.warning(f"Session invalid for user {user_id}: {e}. Marking inactive.")
            await deactivate_user_session(user_id)
            return False
        except Exception as e:
            logger.error(f"Failed to start userbot for user {user_id}: {e}")
            return False

    async def stop_userbot(self, user_id: int) -> None:
        # Signal any active tagall tasks for this user to stop
        for (uid, chat_id), event in list(ACTIVE_TAGALL_TASKS.items()):
            if uid == user_id:
                event.set()

        app = self.clients.pop(user_id, None)
        if app:
            try:
                await app.stop()
                logger.info(f"Stopped userbot for user {user_id}")
            except Exception as e:
                logger.error(f"Error stopping userbot for user {user_id}: {e}")

    async def stop_all(self) -> None:
        for user_id in list(self.clients.keys()):
            await self.stop_userbot(user_id)

    def is_running(self, user_id: int) -> bool:
        return user_id in self.clients
