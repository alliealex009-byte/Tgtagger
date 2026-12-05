
import logging
from config import *
from tools import *
from pyrogram import Client

# Configure the logger
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s - [%(filename)s:%(lineno)d]'
)

# Create a logger object
logger = logging.getLogger("userbot")
import os
from random import randint
from pyrogram import filters, enums
from pyrogram.raw.functions.channels import GetFullChannel
from pyrogram.raw.functions.messages import GetFullChat
from pyrogram.raw.functions.phone import CreateGroupCall, DiscardGroupCall
from pyrogram.raw.types import InputGroupCall, InputPeerChannel, InputPeerChat

current_dir = os.getcwd()








def get_arg(message):
    msg = cmd_text(message)
    if len(msg) < 2:
        return ""
    msg = msg.replace(" ", "", 1) if msg[1] == " " else msg
    split = msg[1:].replace("\n", " \n").split(" ")
    if " ".join(split[1:]).strip() == "":
        return ""
    return " ".join(split[1:])

@Client.on_message(filters.command("vc1", prefixes=HARDCODED_PREFIXES) & filters.me & filters.group)
@retry()
async def opengc(client, message):
    vctitle = get_arg(message)
    # `flags` was compared against ChatType.CHANNEL, but it held a string and
    # ChatType.CHANNEL is an enum member, so the comparison was always False;
    # the branch it guarded assigned chat.title (a string) to chat_id, which
    # resolve_peer cannot use. The chat id is always the right peer here.
    chat_id = message.chat.id
    try:
        if not vctitle:
            await client.invoke(
CreateGroupCall(
                    peer=(await client.resolve_peer(chat_id)),
                    random_id=randint(10000, 999999999),
            )
)
        else:
            await client.invoke(
                CreateGroupCall(
                    peer=(await client.resolve_peer(chat_id)),
                    random_id=randint(10000, 999999999),
                    title=vctitle,
                )
            )
        title_info = f" with title '<code>{html_esc(vctitle)}</code>'" if vctitle else ""
        await message.edit(styled_success(f"Group Voice Chat started{title_info}."))
    except Exception as e:
        logger.error(f"Failed to start group call: {e}")
        await message.edit(styled_error("Failed to start the group call.", details=str(e)))


@Client.on_message(filters.command("vc0", prefixes=HARDCODED_PREFIXES) & filters.me & filters.group)
@retry()
async def end_group_call(client, message):
    """End the active group call in the chat."""
    try:
        chat_peer = await client.resolve_peer(message.chat.id)

        if isinstance(chat_peer, (InputPeerChannel, InputPeerChat)):
            if isinstance(chat_peer, InputPeerChannel):
                full_chat = (await client.invoke(GetFullChannel(channel=chat_peer))).full_chat
            elif isinstance(chat_peer, InputPeerChat):
                full_chat = (await client.invoke(GetFullChat(chat_id=chat_peer.chat_id))).full_chat

            if full_chat is not None:
                group_call = full_chat.call
                if group_call is not None:
                    await client.invoke(
                        DiscardGroupCall(call=InputGroupCall(id=group_call.id, access_hash=group_call.access_hash))
                    )
                    await message.edit_text(styled_success("Group Voice Chat has been ended."))
                    return
        await message.edit_text(styled_error("No active group call found in this chat."))
    except Exception as e:
        logger.warning(f"End group call failed: {e}")
        await message.edit_text(styled_error("Failed to end the group call.", details=str(e)))






import asyncio
from pyrogram.errors import FloodWait
from pyrogram.raw import functions as raw_functions, types as raw_types
from utils.entities_helper import (
    clear_loop,
    extract_payload_with_entities,
    register_loop,
)


async def _get_active_group_call(client, chat_id):
    chat_peer = await client.resolve_peer(chat_id)
    full_chat = None
    if isinstance(chat_peer, InputPeerChannel):
        full_chat = (await client.invoke(GetFullChannel(channel=chat_peer))).full_chat
    elif isinstance(chat_peer, InputPeerChat):
        full_chat = (await client.invoke(GetFullChat(chat_id=chat_peer.chat_id))).full_chat
    if full_chat is not None and getattr(full_chat, "call", None) is not None:
        gc = full_chat.call
        return InputGroupCall(id=gc.id, access_hash=gc.access_hash)
    return None


def _to_raw_vc_entities(entities):
    if not entities:
        return []
    raw_ents = []
    for ent in entities:
        cid = getattr(ent, "custom_emoji_id", None)
        if cid is not None:
            raw_ents.append(
                raw_types.MessageEntityCustomEmoji(
                    offset=ent.offset,
                    length=ent.length,
                    document_id=int(cid),
                )
            )
    return raw_ents


async def _send_vc_chat_message(client, group_call, text, raw_entities):
    send_fn = getattr(raw_functions.phone, "SendGroupCallMessage", None)
    if send_fn is None:
        raise RuntimeError("Installed Kurigram version does not support SendGroupCallMessage.")

    payload = raw_types.TextWithEntities(text=text, entities=raw_entities)
    return await client.invoke(
        send_fn(
            call=group_call,
            random_id=randint(100000, 999999999),
            message=payload,
        )
    )


@Client.on_message(filters.command("vcchat", prefixes=HARDCODED_PREFIXES) & filters.me & filters.group)
async def vcchat_cmd(client, message):
    """Send a single message into the active Voice Chat / Live Stream comment feed."""
    text, entities = extract_payload_with_entities(message, skip_tokens=1)
    if not text:
        return await message.edit_text("**Usage:** `.vcchat <message>`")

    group_call = await _get_active_group_call(client, message.chat.id)
    if not group_call:
        return await message.edit_text(styled_error("No active Voice Chat found in this group."))

    try:
        await _send_vc_chat_message(client, group_call, text, _to_raw_vc_entities(entities))
        await message.delete()
    except Exception as e:
        await message.edit_text(styled_error("Failed to send VC chat message.", details=str(e)))


@Client.on_message(filters.command(["vcspam", "vcdspam"], prefixes=HARDCODED_PREFIXES) & filters.me & filters.group)
async def vcspam_cmd(client, message):
    """Spam messages inside the active Voice Chat / Live Stream chat (supports Premium emojis & .stop)."""
    cmd = message.command[0].lower()
    parts = cmd_text(message).split(None, 3 if cmd == "vcdspam" else 2)

    if cmd == "vcdspam":
        if len(parts) < 4:
            return await message.edit_text("**Usage:** `.vcdspam <count> <delay_sec> <message>`")
        try:
            count = int(parts[1])
            delay = max(0.3, float(parts[2]))
        except ValueError:
            return await message.edit_text("**ERROR:** Count and delay must be valid numbers.")
        text, entities = extract_payload_with_entities(message, skip_tokens=3)
        if not text:
            text = parts[3]
    else:
        if len(parts) < 3:
            return await message.edit_text(
                "**Usage:** `.vcspam <count> <message>`\n"
                "• `.vcdspam <count> <delay_sec> <message>` (custom delay)\n"
                "• `.stop` or `.stopall` to stop"
            )
        try:
            count = int(parts[1])
        except ValueError:
            return await message.edit_text("**ERROR:** Count must be a number.")
        delay = 0.5
        text, entities = extract_payload_with_entities(message, skip_tokens=2)
        if not text:
            text = parts[2]

    if count < 1 or count > 200:
        return await message.edit_text("**ERROR:** Count must be between 1 and 200.")

    group_call = await _get_active_group_call(client, message.chat.id)
    if not group_call:
        return await message.edit_text(styled_error("No active Voice Chat found in this group."))

    raw_entities = _to_raw_vc_entities(entities)
    stop_event = register_loop(client.me.id, message.chat.id, "vcspam")
    await message.delete()

    try:
        for _ in range(count):
            if stop_event.is_set():
                break
            try:
                await _send_vc_chat_message(client, group_call, text, raw_entities)
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
                continue
            except Exception as e:
                logger.error(f"vcspam error in {message.chat.id}: {e}")
                break
            if not stop_event.is_set():
                await asyncio.sleep(delay)
    finally:
        clear_loop(client.me.id, message.chat.id, "vcspam", stop_event)
