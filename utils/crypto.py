from cryptography.fernet import Fernet, InvalidToken
from config import ENCRYPTION_KEY

_fernet = Fernet(ENCRYPTION_KEY.encode()) if ENCRYPTION_KEY else None


def encrypt_session(session_string: str) -> str:
    if not _fernet:
        return session_string
    return _fernet.encrypt(session_string.encode()).decode()


def decrypt_session(stored_value: str) -> str:
    if not _fernet:
        return stored_value
    try:
        return _fernet.decrypt(stored_value.encode()).decode()
    except InvalidToken:
        # Fallback in case an unencrypted session was already stored
        return stored_value
