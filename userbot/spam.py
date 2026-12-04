import asyncio
import logging
from typing import Dict, Tuple

from pyrogram import Client, filters
from pyrogram.enums import ChatMembersFilter, UserStatus
from pyrogram.errors import FloodWait
from pyrogram.errors.exceptions import PeerFlood, UserRestricted

from config import *
from tools import *
from utils.multi_user import get_effective_delay_by_tg_id

logger = logging.getLogger("spam")

# Active spam stop-events per (user_id, chat_id)
ACTIVE_SPAM_TASKS: Dict[Tuple[int, int], asyncio.Event] = {}


def get_arg(message):
    """Extract Text From Commands"""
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
            "• `.stopspam` (stop running spam)"
        )

    try:
        amount = int(parts[1])
    except ValueError:
        return await message.edit_text("**ERROR:** Count must be a number.")

    if amount < 1 or amount > 500:
        return await message.edit_text("**ERROR:** Count must be between 1 and 500.")

    text = parts[2]
    spam_type = message.command[0].lower()
    task_key = (client.me.id, message.chat.id)
    stop_event = asyncio.Event()
    ACTIVE_SPAM_TASKS[task_key] = stop_event

    await message.delete()

    try:
        for _ in range(amount):
            if stop_event.is_set():
                break
            try:
                if message.reply_to_message:
                    sent = await message.reply_to_message.reply(text)
                else:
                    sent = await client.send_message(message.chat.id, text)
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
        ACTIVE_SPAM_TASKS.pop(task_key, None)


@Client.on_message(filters.command("dspam", prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def delaySpam(client, message):
    parts = cmd_text(message).split(None, 3)
    if len(parts) < 4:
        return await message.edit_text("**Usage:** `.dspam <count> <delay_sec> <text>`")

    reply_to = message.reply_to_message.id if message.reply_to_message else None
    try:
        count = int(parts[1])
    except ValueError:
        return await message.edit_text("**ERROR:** Count must be a number.")

    try:
        delay = max(0.2, float(parts[2]))
    except ValueError:
        return await message.edit_text("**ERROR:** Delay must be a number (in seconds).")

    to_spam = parts[3].strip()
    task_key = (client.me.id, message.chat.id)
    stop_event = asyncio.Event()
    ACTIVE_SPAM_TASKS[task_key] = stop_event

    await message.delete()

    try:
        for _ in range(min(count, 500)):
            if stop_event.is_set():
                break
            try:
                await client.send_message(
                    message.chat.id,
                    to_spam,
                    disable_web_page_preview=True,
                    reply_to_message_id=reply_to,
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
        ACTIVE_SPAM_TASKS.pop(task_key, None)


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

    text = parts[2]
    task_key = (client.me.id, message.chat.id)
    stop_event = asyncio.Event()
    ACTIVE_SPAM_TASKS[task_key] = stop_event

    await message.delete()

    try:
        for _ in range(amount):
            if stop_event.is_set():
                break
            try:
                if message.reply_to_message:
                    await message.reply_to_message.reply(text)
                else:
                    await client.send_message(message.chat.id, text)
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
            except Exception as e:
                logger.error(f"fastspam error: {e}")
                break
    finally:
        ACTIVE_SPAM_TASKS.pop(task_key, None)


@Client.on_message(filters.command(["stopspam", "cancelspam"], prefixes=HARDCODED_PREFIXES) & filters.me)
async def stop_spam_cmd(client, message):
    task_key = (client.me.id, message.chat.id)
    ev = ACTIVE_SPAM_TASKS.get(task_key)
    if ev:
        ev.set()
        await message.edit_text("🛑 **Stopped active spam in this chat.**")
    else:
        await message.edit_text("ℹ️ **No active spam running in this chat.**")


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


@Client.on_message(filters.command(["cancel", "stoptag"], prefixes=HARDCODED_PREFIXES) & filters.me)
@retry()
async def cancel_spam(client, message):
    stopped_any = False
    ev = ACTIVE_SPAM_TASKS.get((client.me.id, message.chat.id))
    if ev:
        ev.set()
        stopped_any = True
    if message.chat.id in spam_chats:
        try:
            spam_chats.remove(message.chat.id)
            stopped_any = True
        except Exception:
            pass
    if stopped_any:
        return await message.edit("**🛑 Stopped active TagAll / Spam.**")
    return await message.edit("**Looks like there is no active tagall or spam here.**")
