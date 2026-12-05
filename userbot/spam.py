import asyncio
import logging

from pyrogram import Client, filters
from pyrogram.enums import ChatMembersFilter, ParseMode, UserStatus
from pyrogram.errors import FloodWait

from config import *
from tools import *
from utils.entities_helper import (
    clear_loop,
    extract_payload_with_entities,
    register_loop,
    stop_loops_for_user,
)
from utils.multi_user import get_effective_delay_by_tg_id

logger = logging.getLogger("spam")


def get_arg(message):
    text_to_return = cmd_text(message)
    if not text_to_return:
        return None
    if " " in text_to_return:
        try:
            return text_to_return.split(None, 1)[1]
        except IndexError:
            return None
    return None


def is_active_user(user):
    return user.status in (UserStatus.ONLINE, UserStatus.RECENTLY, UserStatus.LAST_WEEK)


async def _send_with_entities(client, chat_id, text, entities, reply_to_message=None):
    kwargs = {"disable_web_page_preview": True}
    if entities:
        kwargs["entities"] = entities
        kwargs["parse_mode"] = ParseMode.DISABLED
    if reply_to_message is not None:
        return await reply_to_message.reply(text, **kwargs)
    return await client.send_message(chat_id, text, **kwargs)


@Client.on_message(filters.command(["spam", "statspam", "slowspam"], prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def spam(client, message):
    if message.chat.id == -1001806816712:
        return await message.edit_text("⛔ Spamming is disabled in this support group.")

    parts = cmd_text(message).split(None, 2)
    if len(parts) < 3:
        return await message.edit_text(
            "**Usage:** `.spam <count> <text>`\n"
            "• `.slowspam <count> <text>` (2s delay)\n"
            "• `.dspam <count> <delay_sec> <text>` (custom delay)\n"
            "• `.stop` or `.stopspam` (stop active spam)"
        )

    try:
        amount = int(parts[1])
    except ValueError:
        return await message.edit_text("**ERROR:** Count must be a number.")

    if amount < 1 or amount > 500:
        return await message.edit_text("**ERROR:** Count must be between 1 and 500.")

    text, entities = extract_payload_with_entities(message, skip_tokens=2)
    if not text:
        text = parts[2]
    spam_type = message.command[0].lower()

    stop_event = register_loop(client.me.id, message.chat.id, "spam")
    await message.delete()

    try:
        for _ in range(amount):
            if stop_event.is_set():
                break
            try:
                sent = await _send_with_entities(
                    client, message.chat.id, text, entities, message.reply_to_message
                )
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
                continue
            except Exception as e:
                logger.error(f"Spam error: {e}")
                break

            if spam_type == "statspam":
                await asyncio.sleep(0.2)
                try:
                    await sent.delete()
                except Exception:
                    pass
            elif spam_type == "spam":
                await asyncio.sleep(0.25)
            elif spam_type == "slowspam":
                await asyncio.sleep(2.0)
    finally:
        clear_loop(client.me.id, message.chat.id, "spam", stop_event)


@Client.on_message(filters.command("dspam", prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def delaySpam(client, message):
    parts = cmd_text(message).split(None, 3)
    if len(parts) < 4:
        return await message.edit_text("**Usage:** `.dspam <count> <delay_sec> <text>`")

    try:
        count = int(parts[1])
    except ValueError:
        return await message.edit_text("**ERROR:** Count must be a number.")

    try:
        delay = max(0.2, float(parts[2]))
    except ValueError:
        return await message.edit_text("**ERROR:** Delay must be a number (in seconds).")

    to_spam, entities = extract_payload_with_entities(message, skip_tokens=3)
    if not to_spam:
        to_spam = parts[3].strip()

    stop_event = register_loop(client.me.id, message.chat.id, "dspam")
    await message.delete()

    try:
        for _ in range(min(count, 500)):
            if stop_event.is_set():
                break
            try:
                await _send_with_entities(
                    client, message.chat.id, to_spam, entities, message.reply_to_message
                )
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
                continue
            except Exception as e:
                logger.error(f"dspam error: {e}")
                break
            if not stop_event.is_set():
                await asyncio.sleep(delay)
    finally:
        clear_loop(client.me.id, message.chat.id, "dspam", stop_event)


@Client.on_message(filters.command("fastspam", prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def fastspam(client, message):
    if message.chat.id == -1001806816712:
        return await message.edit_text("⛔ Spamming is disabled in this support group.")

    parts = cmd_text(message).split(None, 2)
    if len(parts) < 3:
        return await message.edit_text("**Usage:** `.fastspam <count> <text>`")

    try:
        amount = int(parts[1])
    except ValueError:
        return await message.edit_text("**ERROR:** Count must be a number.")

    if amount < 1 or amount > 500:
        return await message.edit_text("**ERROR:** Count must be between 1 and 500.")

    text, entities = extract_payload_with_entities(message, skip_tokens=2)
    if not text:
        text = parts[2]

    stop_event = register_loop(client.me.id, message.chat.id, "fastspam")
    await message.delete()

    try:
        for _ in range(amount):
            if stop_event.is_set():
                break
            try:
                await _send_with_entities(
                    client, message.chat.id, text, entities, message.reply_to_message
                )
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
            except Exception as e:
                logger.error(f"fastspam error: {e}")
                break
    finally:
        clear_loop(client.me.id, message.chat.id, "fastspam", stop_event)


@Client.on_message(filters.command(["tagall", "tagadmins", "tagactive", "tagactiveonly", "tagevery"], prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def mentionall(client, message):
    await message.delete()
    chat_id = message.chat.id
    cmd = message.command[0].lower()
    direp = message.reply_to_message
    args = get_arg(message)

    if not direp and not args:
        return await message.reply("**Give a message or reply to a message!**")

    if chat_id not in spam_chats:
        spam_chats.append(chat_id)

    usrnum = 0
    usrtxt = ""

    try:
        chat_members = []
        admins = []

        async for admin in client.get_chat_members(chat_id, filter=ChatMembersFilter.ADMINISTRATORS):
            admins.append(admin.user.id)

        if cmd == "tagall":
            async for usr in client.get_chat_members(chat_id):
                chat_members.append(usr)
        elif cmd == "tagadmins":
            async for usr in client.get_chat_members(chat_id, filter=ChatMembersFilter.ADMINISTRATORS):
                chat_members.append(usr)
        elif cmd == "tagactive":
            async for usr in client.get_chat_members(chat_id, filter=ChatMembersFilter.RECENT):
                if is_active_user(usr.user):
                    chat_members.append(usr)
        elif cmd == "tagactiveonly":
            async for usr in client.get_chat_members(chat_id, filter=ChatMembersFilter.RECENT):
                if is_active_user(usr.user) and usr.user.id not in admins:
                    chat_members.append(usr)
        elif cmd == "tagevery":
            async for usr in client.get_chat_members(chat_id):
                if usr.user.id not in admins:
                    chat_members.append(usr)

        for usr in chat_members:
            if chat_id not in spam_chats:
                break

            usrnum += 1
            display = html_esc(usr.user.first_name or "user")
            usrtxt += f'<a href="tg://user?id={usr.user.id}">{display}</a>, '

            if usrnum == 1:
                if args:
                    txt = f"{args}\n{usrtxt}"
                    await client.send_message(chat_id, txt)
                elif direp:
                    await direp.reply(usrtxt)

                await asyncio.sleep(get_effective_delay_by_tg_id(client.me.id))
                usrnum = 0
                usrtxt = ""

        if usrnum > 0:
            if args:
                txt = f"{args}\n{usrtxt}"
                await client.send_message(chat_id, txt)
            elif direp:
                await direp.reply(usrtxt)

    except Exception as e:
        await message.reply(f"**Error:** {str(e)}")
    finally:
        if chat_id in spam_chats:
            spam_chats.remove(chat_id)


@Client.on_message(
    filters.command(["stop", "stopspam", "cancelspam", "stopall", "cancel", "stoptag"], prefixes=HARDCODED_PREFIXES)
    & filters.me
)
async def universal_stop_cmd(client, message):
    cmd = message.command[0].lower()
    chat_scope = None if cmd == "stopall" else message.chat.id
    stopped_count = stop_loops_for_user(client.me.id, chat_id=chat_scope)

    if cmd == "stopall":
        if spam_chats:
            stopped_count += len(spam_chats)
            spam_chats.clear()
    elif message.chat.id in spam_chats:
        try:
            spam_chats.remove(message.chat.id)
            stopped_count += 1
        except Exception:
            pass

    if stopped_count > 0:
        scope_txt = "all chats" if cmd == "stopall" else "this chat"
        await message.edit_text(f"🛑 **Stopped {stopped_count} active task(s) in {scope_txt}.**")
    else:
        await message.edit_text("ℹ️ **No active spam, DM spam, or tagall running.**")
