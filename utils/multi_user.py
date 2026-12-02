import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken
from convopyro import Conversation
from pyrogram import Client
from pyrogram.errors import AuthKeyUnregistered, SessionRevoked, UserDeactivated

from config import (
    API_HASH,
    API_ID,
    ENCRYPTION_KEY,
    EXTRA_PLUGINS_DIR,
    SUDO,
    TAG_DELAY,
    USER_TO_TG,
    active,
    bot_users_col,
    clamp_delay,
    clients,
    deployer_accounts_col,
    loaded_extra_plugins,
    queues,
    settings_col,
    songs_client,
    user_sessions,
)

logger = logging.getLogger("userbot.multi_user")

_fernet = Fernet(ENCRYPTION_KEY.encode()) if ENCRYPTION_KEY else None

# Shared in-memory conversation states for deployer & owner panel
LOGIN_STATES: Dict[int, Dict[str, Any]] = {}
OWNER_STATES: Dict[int, str] = {}


def encrypt_session(session_string: str) -> str:
    if not _fernet:
        return session_string
    return _fernet.encrypt(session_string.encode()).decode()


def decrypt_session(stored: str) -> str:
    if not _fernet:
        return stored
    try:
        return _fernet.decrypt(stored.encode()).decode()
    except InvalidToken:
        return stored


# --- Bot Users (Broadcast & Stats) ---

def upsert_bot_user(user_id: int, first_name: str, username: Optional[str]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    bot_users_col.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "first_name": first_name,
                "username": username,
                "last_seen": now,
            },
            "$setOnInsert": {"joined_at": now},
        },
        upsert=True,
    )


def get_all_bot_user_ids() -> List[int]:
    return [doc["user_id"] for doc in bot_users_col.find({}, {"user_id": 1}) if "user_id" in doc]


# --- Global Settings (5-60s Delay & Permissions) ---

def get_global_settings() -> Dict[str, Any]:
    doc = settings_col.find_one({"_id": "global"}) or {}
    return {
        "tag_delay": clamp_delay(doc.get("tag_delay", TAG_DELAY)),
        "allow_all_custom_delay": bool(doc.get("allow_all_custom_delay", False)),
    }


def set_global_delay(delay: float) -> float:
    clamped = clamp_delay(delay)
    settings_col.update_one(
        {"_id": "global"},
        {"$set": {"tag_delay": clamped, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return clamped


def set_allow_all_custom_delay(allowed: bool) -> None:
    settings_col.update_one(
        {"_id": "global"},
        {"$set": {"allow_all_custom_delay": allowed, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )


# --- Deployer Accounts & Per-User Delay ---

def save_user_account(
    user_id: int,
    tg_account_id: int,
    first_name: str,
    username: Optional[str],
    session_string: str,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    deployer_accounts_col.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "tg_account_id": tg_account_id,
                "first_name": first_name,
                "username": username,
                "session_string": encrypt_session(session_string),
                "is_active": True,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
                "can_set_delay": False,
                "custom_delay": None,
            },
        },
        upsert=True,
    )


def get_user_account(user_id: int) -> Optional[Dict[str, Any]]:
    doc = deployer_accounts_col.find_one({"user_id": user_id})
    if not doc:
        return None
    doc = dict(doc)
    doc["session_string"] = decrypt_session(doc["session_string"])
    return doc


def get_all_active_accounts() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for doc in deployer_accounts_col.find({"is_active": True}):
        d = dict(doc)
        d["session_string"] = decrypt_session(d["session_string"])
        out.append(d)
    return out


def deactivate_user_account(user_id: int) -> None:
    deployer_accounts_col.update_one(
        {"user_id": user_id},
        {"$set": {"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )


def delete_user_account(user_id: int) -> None:
    deployer_accounts_col.delete_one({"user_id": user_id})


def set_user_delay_permission(user_id: int, allowed: bool) -> bool:
    res = deployer_accounts_col.update_one(
        {"user_id": user_id},
        {"$set": {"can_set_delay": allowed, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return res.matched_count > 0


def set_user_custom_delay(user_id: int, delay: Optional[float]) -> Optional[float]:
    val = clamp_delay(delay) if delay is not None else None
    deployer_accounts_col.update_one(
        {"user_id": user_id},
        {"$set": {"custom_delay": val, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return val


def can_user_set_delay(user_id: int) -> bool:
    settings = get_global_settings()
    if settings["allow_all_custom_delay"]:
        return True
    doc = deployer_accounts_col.find_one({"user_id": user_id}, {"can_set_delay": 1})
    return bool(doc and doc.get("can_set_delay", False))


def get_effective_delay(user_id: int) -> float:
    settings = get_global_settings()
    global_delay = settings["tag_delay"]
    doc = deployer_accounts_col.find_one({"user_id": user_id})
    if doc and (settings["allow_all_custom_delay"] or doc.get("can_set_delay", False)):
        if doc.get("custom_delay") is not None:
            return clamp_delay(doc["custom_delay"])
    return global_delay


def get_effective_delay_by_tg_id(tg_account_id: int) -> float:
    settings = get_global_settings()
    global_delay = settings["tag_delay"]
    doc = deployer_accounts_col.find_one({"tg_account_id": tg_account_id})
    if doc and (settings["allow_all_custom_delay"] or doc.get("can_set_delay", False)):
        if doc.get("custom_delay") is not None:
            return clamp_delay(doc["custom_delay"])
    return global_delay


def get_deployer_stats() -> Dict[str, Any]:
    all_bot_users = list(bot_users_col.find({}, {"user_id": 1}))
    all_accs = list(deployer_accounts_col.find({}, {"is_active": 1}))
    active_accs = [a for a in all_accs if a.get("is_active")]
    settings = get_global_settings()
    return {
        "total_bot_users": len(all_bot_users),
        "total_sessions": len(all_accs),
        "active_sessions": len(active_accs),
        "running_clients": len(clients),
        "global_delay": settings["tag_delay"],
        "allow_all_custom_delay": settings["allow_all_custom_delay"],
    }


# --- Multi-User Userbot Lifecycle ---

async def start_userbot_session(user_id: int, session_string: str) -> bool:
    await stop_userbot_session(user_id)

    ub = Client(
        f"userbot_{user_id}",
        api_id=API_ID,
        api_hash=API_HASH,
        session_string=session_string,
        in_memory=True,
        plugins=dict(root="userbot"),
    )
    Conversation(ub)

    try:
        await ub.start()
        me = ub.me
        clients[me.id] = ub
        USER_TO_TG[user_id] = me.id

        # Load sudoers
        udata = user_sessions.find_one({"user_id": me.id})
        if udata and "sudoers" in udata:
            SUDO[me.id] = udata["sudoers"]

        # Initialize PyTgCalls for VC Player if available
        try:
            from pytgcalls import PyTgCalls
            from tools import (
                CALL_GONE_FILTER,
                STREAM_END_FILTER,
                call_gone_handler,
                stream_end_handler,
            )

            call_py = PyTgCalls(ub)
            call_py.add_handler(stream_end_handler, STREAM_END_FILTER)
            call_py.add_handler(call_gone_handler, CALL_GONE_FILTER)
            await call_py.start()
            songs_client[me.id] = call_py
            queues[f"dic_{me.id}"] = {}
            active[me.id] = []
        except Exception as e:
            logger.debug(f"PyTgCalls skipped for user {user_id}: {e}")

        # Load extra plugins if any
        try:
            from plugin_loader import load_extra_plugins
            loaded_extra_plugins.extend(load_extra_plugins(ub, EXTRA_PLUGINS_DIR))
        except Exception:
            pass

        logger.info(f"Started userbot for bot user {user_id} -> TG {me.id} (@{me.username or me.first_name})")
        return True
    except (AuthKeyUnregistered, SessionRevoked, UserDeactivated) as e:
        logger.warning(f"Session invalid for user {user_id}: {e}")
        deactivate_user_account(user_id)
        return False
    except Exception as e:
        logger.error(f"Failed to start userbot for user {user_id}: {e}")
        return False


async def stop_userbot_session(user_id: int) -> None:
    tg_id = USER_TO_TG.pop(user_id, None)
    if tg_id is None:
        acc = get_user_account(user_id)
        if acc:
            tg_id = acc.get("tg_account_id")

    if tg_id is not None:
        call_py = songs_client.pop(tg_id, None)
        if call_py:
            try:
                await call_py.stop()
            except Exception:
                pass
        ub = clients.pop(tg_id, None)
        if ub:
            try:
                await ub.stop()
            except Exception:
                pass
