from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorClient

from config import MONGO_URI, MONGO_DB_NAME
from utils.crypto import encrypt_session, decrypt_session

client = AsyncIOMotorClient(MONGO_URI)
db = client[MONGO_DB_NAME]
users_col = db["users"]
tag_logs_col = db["tag_logs"]


async def init_db() -> None:
    await users_col.create_index("user_id", unique=True)
    await users_col.create_index("is_active")
    await tag_logs_col.create_index([("user_id", 1), ("created_at", -1)])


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
            "$setOnInsert": {"created_at": now},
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
