import os
from typing import Set
from dotenv import load_dotenv

load_dotenv()


def _get_required_env(key: str) -> str:
    value = os.getenv(key, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {key}")
    return value


def _parse_owner_ids(raw: str) -> Set[int]:
    ids: Set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


API_ID: int = int(_get_required_env("API_ID"))
API_HASH: str = _get_required_env("API_HASH")
BOT_TOKEN: str = _get_required_env("BOT_TOKEN")

OWNER_IDS: Set[int] = _parse_owner_ids(os.getenv("OWNER_IDS", ""))

MONGO_URI: str = _get_required_env("MONGO_URI")
MONGO_DB_NAME: str = os.getenv("MONGO_DB_NAME", "telegram_tagall_bot").strip()

MIN_TAG_DELAY: float = float(os.getenv("MIN_TAG_DELAY", "5.0"))
MAX_TAG_DELAY: float = float(os.getenv("MAX_TAG_DELAY", "60.0"))


def clamp_delay(value: float) -> float:
    return max(MIN_TAG_DELAY, min(MAX_TAG_DELAY, float(value)))


TAG_DELAY: float = clamp_delay(float(os.getenv("TAG_DELAY", "5.0")))
BOT_OWNER: str = os.getenv("BOT_OWNER", "@Advik_prakashh").strip()
WELCOME_IMAGE: str = os.getenv("WELCOME_IMAGE", "assets/welcome.png").strip()
ENCRYPTION_KEY: str = os.getenv("ENCRYPTION_KEY", "").strip()
