import os
from dotenv import load_dotenv

load_dotenv()


def _get_required_env(key: str) -> str:
    value = os.getenv(key, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {key}")
    return value


API_ID: int = int(_get_required_env("API_ID"))
API_HASH: str = _get_required_env("API_HASH")
BOT_TOKEN: str = _get_required_env("BOT_TOKEN")

MONGO_URI: str = _get_required_env("MONGO_URI")
MONGO_DB_NAME: str = os.getenv("MONGO_DB_NAME", "telegram_tagall_bot").strip()

TAG_DELAY: float = float(os.getenv("TAG_DELAY", "1.5"))
ENCRYPTION_KEY: str = os.getenv("ENCRYPTION_KEY", "").strip()
