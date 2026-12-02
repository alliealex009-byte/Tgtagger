from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorClient

from config import MONGO_DB_NAME, MONGO_URI, TAG_DELAY, clamp_delay
from utils.crypto import decrypt_session, encrypt_session

client = AsyncIOMotorClient(MONGO_URI)
db = client[MONGO_DB_NAME]

users_col = db["users"]
bot_users_col = db["bot_users"]
settings_col = db["settings"]
tag_logs_col = db["tag_logs"]


async def init_db() -> None:
    await users_col.create_index("user_id", unique=True)
    await users_col.create_index("is_active")
    await bot_users_col.create_index("user_id", unique=True)
    await tag_logs_col.create_index([("user_id", 1), ("created_at", -1)])

    # Ensure global settings document exists
    await settings_col.update_one(
        {"_id": "global"},
        {
            "$setOnInsert": {
                "tag_delay": TAG_DELAY,
                "allow_all_custom_delay": False,
                "updated_at": datetime.now(timezone.utc),
            }
        },
        upsert=True,
    )


# --- Bot Users (for Broadcast & Stats) ---

async def upsert_bot_user(user_id: int, first_name: str, username: Optional[str]) -> None:
    now = datetime.now(timezone.utc)
    await bot_users_col.update_one(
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


async def get_all_bot_user_ids() -> List[int]:
    ids: List[int] = []
    async for doc in bot_users_col.find({}, {"user_id": 1}):
        ids.append(doc["user_id"])
    return ids


# --- Global Settings (Delay & Permissions) ---

async def get_global_settings() -> Dict[str, Any]:
    doc = await settings_col.find_one({"_id": "global"})
    if not doc:
        return {"tag_delay": TAG_DELAY, "allow_all_custom_delay": False}
    return {
        "tag_delay": clamp_delay(doc.get("tag_delay", TAG_DELAY)),
        "allow_all_custom_delay": bool(doc.get("allow_all_custom_delay", False)),
    }


async def set_global_delay(delay: float) -> float:
    clamped = clamp_delay(delay)
    await settings_col.update_one(
        {"_id": "global"},
        {"$set": {"tag_delay": clamped, "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return clamped


async def set_allow_all_custom_delay(allowed: bool) -> None:
    await settings_col.update_one(
        {"_id": "global"},
        {"$set": {"allow_all_custom_delay": allowed, "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


# --- Userbot Sessions & Per-User Delay ---

async def save_user_session(
    user_id: int,
    tg_account_id: int,
    first_name: str,
    username: Optional[str],
    session_string: str,
) -> None:
    now = datetime.now(timezone.utc)
    encrypted = encrypt_session(session_string)
    await users_col.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "tg_account_id": tg_account_id,
                "first_name": first_name,
                "username": username,
                "session_string": encrypted,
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


async def get_user_session(user_id: int) -> Optional[Dict[str, Any]]:
    doc = await users_col.find_one({"user_id": user_id})
    if not doc:
        return None
    doc["session_string"] = decrypt_session(doc["session_string"])
    return doc


async def get_all_active_sessions() -> List[Dict[str, Any]]:
    cursor = users_col.find({"is_active": True})
    results: List[Dict[str, Any]] = []
    async for doc in cursor:
        doc["session_string"] = decrypt_session(doc["session_string"])
        results.append(doc)
    return results


async def deactivate_user_session(user_id: int) -> None:
    await users_col.update_one(
        {"user_id": user_id},
        {"$set": {"is_active": False, "updated_at": datetime.now(timezone.utc)}},
    )


async def delete_user_session(user_id: int) -> None:
    await users_col.delete_one({"user_id": user_id})


async def set_user_delay_permission(user_id: int, allowed: bool) -> bool:
    res = await users_col.update_one(
        {"user_id": user_id},
        {"$set": {"can_set_delay": allowed, "updated_at": datetime.now(timezone.utc)}},
    )
    return res.matched_count > 0


async def set_user_custom_delay(user_id: int, delay: Optional[float]) -> Optional[float]:
    val = clamp_delay(delay) if delay is not None else None
    await users_col.update_one(
        {"user_id": user_id},
        {"$set": {"custom_delay": val, "updated_at": datetime.now(timezone.utc)}},
    )
    return val


async def can_user_set_delay(user_id: int) -> bool:
    settings = await get_global_settings()
    if settings["allow_all_custom_delay"]:
        return True
    doc = await users_col.find_one({"user_id": user_id}, {"can_set_delay": 1})
    return bool(doc and doc.get("can_set_delay", False))


async def get_effective_delay(user_id: int) -> float:
    settings = await get_global_settings()
    global_delay = settings["tag_delay"]
    doc = await users_col.find_one({"user_id": user_id}, {"can_set_delay": 1, "custom_delay": 1})
    if doc and (settings["allow_all_custom_delay"] or doc.get("can_set_delay", False)):
        if doc.get("custom_delay") is not None:
            return clamp_delay(doc["custom_delay"])
    return global_delay


# --- TagAll Logs & Stats ---

async def log_tagall_run(
    user_id: int,
    chat_id: int,
    chat_title: str,
    tagged_count: int,
    stopped_early: bool,
) -> None:
    await tag_logs_col.insert_one(
        {
            "user_id": user_id,
            "chat_id": chat_id,
            "chat_title": chat_title,
            "tagged_count": tagged_count,
            "stopped_early": stopped_early,
            "created_at": datetime.now(timezone.utc),
        }
    )


async def get_bot_stats() -> Dict[str, Any]:
    total_bot_users = await bot_users_col.count_documents({})
    total_sessions = await users_col.count_documents({})
    active_sessions = await users_col.count_documents({"is_active": True})
    total_runs = await tag_logs_col.count_documents({})

    pipeline = [{"$group": {"_id": None, "total_tagged": {"$sum": "$tagged_count"}}}]
    agg = await tag_logs_col.aggregate(pipeline).to_list(length=1)
    total_tagged = agg[0]["total_tagged"] if agg else 0
    settings = await get_global_settings()

    return {
        "total_bot_users": total_bot_users,
        "total_sessions": total_sessions,
        "active_sessions": active_sessions,
        "total_runs": total_runs,
        "total_tagged": total_tagged,
        "global_delay": settings["tag_delay"],
        "allow_all_custom_delay": settings["allow_all_custom_delay"],
    }
