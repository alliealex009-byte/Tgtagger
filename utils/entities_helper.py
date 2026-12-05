import asyncio
import copy
import re
from typing import Dict, List, Optional, Tuple

from pyrogram.types import Message, MessageEntity

# Shared active task stop events: (user_id, chat_id, task_type) -> asyncio.Event
ACTIVE_LOOP_EVENTS: Dict[Tuple[int, int, str], asyncio.Event] = {}


def register_loop(user_id: int, chat_id: int, task_type: str) -> asyncio.Event:
    key = (user_id, chat_id, task_type)
    # Stop any existing loop of the same type in this chat first
    old = ACTIVE_LOOP_EVENTS.get(key)
    if old:
        old.set()
    ev = asyncio.Event()
    ACTIVE_LOOP_EVENTS[key] = ev
    return ev


def clear_loop(user_id: int, chat_id: int, task_type: str, ev: asyncio.Event) -> None:
    key = (user_id, chat_id, task_type)
    if ACTIVE_LOOP_EVENTS.get(key) is ev:
        ACTIVE_LOOP_EVENTS.pop(key, None)


def stop_loops_for_user(user_id: int, chat_id: Optional[int] = None) -> int:
    stopped = 0
    for (uid, cid, _ttype), ev in list(ACTIVE_LOOP_EVENTS.items()):
        if uid == user_id and (chat_id is None or cid == chat_id):
            ev.set()
            stopped += 1
    return stopped


def extract_payload_with_entities(
    message: Message, skip_tokens: int
) -> Tuple[str, Optional[List[MessageEntity]]]:
    """Extract the message text after `skip_tokens` whitespace tokens while preserving
    all Telegram entities (including Telegram Premium CUSTOM_EMOJI) with accurate UTF-16 offsets.
    """
    full_text = message.text or ""
    if not full_text:
        return "", None

    # Locate the character offset right after `skip_tokens` tokens
    pattern = r"^\s*(?:\S+\s+){" + str(skip_tokens) + r"}"
    m = re.match(pattern, full_text)
    if not m:
        return "", None

    start_idx = m.end()
    sub_text = full_text[start_idx:]
    if not sub_text:
        return "", None

    entities = message.entities or []
    if not entities:
        return sub_text, None

    # Telegram entity offsets & lengths are measured in UTF-16 code units
    utf16_shift = len(full_text[:start_idx].encode("utf-16-le")) // 2
    sub_utf16_len = len(sub_text.encode("utf-16-le")) // 2

    shifted: List[MessageEntity] = []
    for ent in entities:
        if ent.offset >= utf16_shift and (ent.offset + ent.length) <= (utf16_shift + sub_utf16_len):
            ent_copy = copy.copy(ent)
            ent_copy.offset = ent.offset - utf16_shift
            shifted.append(ent_copy)

    return sub_text, (shifted or None)
