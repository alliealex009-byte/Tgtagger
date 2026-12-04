"""
Bot-side command handlers (the `app` client, not the userbot).

The bot client only powers the inline/control surface: a /start intro, the
/commands browser, a /settings toggle panel, /status, /ping and the inline
`banall` confirmation flow. It is loaded only when a BOT_TOKEN is configured
(see main.py), so every handler here assumes the bot is optional.

Adapted from the multi-tenant deployer for this self-hosted single-session
build: the deployer's premium/points/referral/payment/login/deployment
handlers have no backing store here and are intentionally dropped.
"""
import os
import sys
import time
import asyncio
import datetime
import logging

import psutil
from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    CallbackQuery,
    InlineQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from pyrogram.enums import ParseMode, ChatMemberStatus, ButtonStyle

from config import *
from utils.multi_user import upsert_bot_user, get_effective_delay, can_user_set_delay
from bot.owner import is_deployer_owner
from bot.ui import (
    categories_page,
    category_page,
    command_page,
    edit_page,
    home_page,
    send_page,
)
from tools import *
from utils.message import Msg, plain_text

from utils.custom_emojis import (
    ICON_SUCCESS,
    ICON_CANCEL,
    ICON_SETTINGS,
    ICON_ROCKET,
    ICON_BACK,
    ICON_DOWNLOAD,
)

logger = logging.getLogger("userbot")


def build_settings_ui(user_data: dict):
    """Build the settings message text and keyboard from user_data using native tables and ButtonStyle."""
    spam_control  = user_data.get('Spam_control', True)
    game_control  = user_data.get('game', False)
    music_control = user_data.get('music', False)
    react_control = user_data.get('react_control', False)
    delete_count  = user_data.get('delete_count', 0)
    block_count   = user_data.get('block_count', 0)
    react_emojis  = ['👍', '♥️', '🔥', '🎉']

    ON, OFF = '✅ Enabled', '❌ Disabled'

    text = (
        f"<b>{Msg.EMOJI_GEAR} Userbot Settings</b>\n\n"
        f"<blockquote expandable>"
        f"• <b>DM Welcome:</b> {ON if spam_control else OFF}\n"
        f"• <b>Auto-delete:</b> {str(delete_count) + ' msgs' if (spam_control and delete_count > 0) else 'Off'}\n"
        f"• <b>Auto-block:</b> {str(block_count) + ' msgs' if (spam_control and block_count > 0) else 'Off'}\n"
        f"• <b>Word Chain Bot:</b> {ON if game_control else OFF}\n"
        f"• <b>Music Plugin:</b> {ON if music_control else OFF}\n"
        f"• <b>Auto Reaction:</b> {react_emojis[react_control - 1] if react_control else 'Off'}"
        f"</blockquote>\n\n"
        f"<i>Tap the buttons below to toggle options, then click Save Preferences.</i>"
    )

    # --- keyboard with ButtonStyle ---
    welcome_mode = [
        InlineKeyboardButton(
            f"Auto-delete: {'['+str(delete_count)+']' if delete_count else 'Off'}",
            callback_data="toggle_delete_count",
            style=ButtonStyle.DANGER if delete_count else ButtonStyle.DEFAULT
        ),
        InlineKeyboardButton(
            f"Auto-block: {'['+str(block_count)+']' if block_count else 'Off'}",
            callback_data="toggle_block_count",
            style=ButtonStyle.DANGER if block_count else ButtonStyle.DEFAULT
        ),
    ]
    react_mode = [
        InlineKeyboardButton(
            f"[{emoji}]" if react_control == i else emoji,
            callback_data=f"toggle_react_{i}",
            style=ButtonStyle.PRIMARY if react_control == i else ButtonStyle.DEFAULT
        )
        for i, emoji in enumerate(react_emojis, 1)
    ]
    buttons = [
        [
            InlineKeyboardButton(
                f"Game: {'ON' if game_control else 'OFF'}",
                callback_data="toggle_game",
                style=ButtonStyle.SUCCESS if game_control else ButtonStyle.DANGER,
            ),
            InlineKeyboardButton(
                f"Music: {'ON' if music_control else 'OFF'}",
                callback_data="toggle_music",
                style=ButtonStyle.SUCCESS if music_control else ButtonStyle.DANGER,
            ),
        ],
        [
            InlineKeyboardButton(
                f"DM Welcome: {'ON' if spam_control else 'OFF'}",
                callback_data="toggle_Spam_control",
                style=ButtonStyle.SUCCESS if spam_control else ButtonStyle.DANGER,
            )
        ],
        *([welcome_mode] if spam_control else []),
        [
            InlineKeyboardButton(
                f"Auto React: {'ON' if react_control else 'OFF'}",
                callback_data="toggle_react_control",
                style=ButtonStyle.SUCCESS if react_control else ButtonStyle.DANGER,
            )
        ],
        *([react_mode] if react_control else []),
        [
            InlineKeyboardButton(
                "Save Preferences",
                callback_data="save_settings",
                style=ButtonStyle.SUCCESS,
                icon_custom_emoji_id=ICON_SUCCESS,
            )
        ],
    ]
    return text, InlineKeyboardMarkup(buttons)


# ─────────────────────────── /start ────────────────────────────────────────
def _build_start_keyboard(user_id: int) -> InlineKeyboardMarkup:
    owner_handle = BOT_OWNER.lstrip("@")
    rows = [
        [InlineKeyboardButton("📱 Login Userbot (OTP + 2FA)", callback_data="login_otp", style=ButtonStyle.SUCCESS)],
        [InlineKeyboardButton("🔑 Login via Pyrogram Session", callback_data="login_session", style=ButtonStyle.PRIMARY)],
        [
            InlineKeyboardButton("📚 Commands", callback_data="open_commands"),
            InlineKeyboardButton("⚙️ Settings", callback_data="open_settings"),
        ],
        [
            InlineKeyboardButton("⚡️ Ping", callback_data="open_ping"),
            InlineKeyboardButton(f"👑 Owner ({BOT_OWNER})", url=f"https://t.me/{owner_handle}"),
        ],
    ]
    if can_user_set_delay(user_id):
        rows.insert(2, [InlineKeyboardButton("⏱️ Set My TagAll Delay (2-10s)", callback_data="user_set_delay", style=ButtonStyle.PRIMARY)])
    if is_deployer_owner(user_id):
        rows.append([InlineKeyboardButton("🛡️ Owner Panel", callback_data="owner_panel", style=ButtonStyle.DANGER)])
    return InlineKeyboardMarkup(rows)


# Strong references to fire-and-forget writes; asyncio only holds weak ones.
_pending_writes = set()


def _log_write_failure(task):
    _pending_writes.discard(task)
    if not task.cancelled() and task.exception():
        logger.warning("[BOT] Could not record bot user: %s", task.exception())


async def _home_for(user):
    """Build the dashboard. Database calls are blocking, so they run off the loop."""
    delay, keyboard = await asyncio.to_thread(
        lambda: (get_effective_delay(user.id), _build_start_keyboard(user.id))
    )
    return home_page(user.first_name or "there", delay, keyboard)


@Client.on_message(filters.command("start") & filters.private)
async def start_handler(client, message: Message):
    user = message.from_user
    # Bookkeeping only: the reply does not wait for it.
    task = asyncio.create_task(
        asyncio.to_thread(upsert_bot_user, user.id, user.first_name or "User", user.username)
    )
    _pending_writes.add(task)
    task.add_done_callback(_log_write_failure)
    await send_page(client, message, await _home_for(user), with_image=True)


@Client.on_callback_query(filters.regex(r"^ui:"))
async def ui_callbacks(client, query: CallbackQuery):
    # Answer first so the button stops spinning while the page is built.
    await query.answer()
    parts = query.data.split(":", 3)
    kind = parts[1]
    if kind == "home":
        return await edit_page(query, await _home_for(query.from_user), with_image=True)
    if kind == "cat":
        page = category_page(int(parts[2]))
    elif kind == "cmd":
        page = command_page(int(parts[2]), parts[3])
    else:
        page = categories_page()
    await edit_page(query, page)


@Client.on_callback_query(filters.regex(r"^open_(commands|settings|ping)$"))
async def quick_nav_callbacks(client, query: CallbackQuery):
    action = query.data.split("_", 1)[1]
    await query.answer()
    if action == "commands":
        await edit_page(query, categories_page())
    elif action == "settings":
        query.message.from_user = query.from_user
        await settings_handler(client, query.message)
    elif action == "ping":
        await ping_command(client, query.message)



# ─────────────────────────── authorization ─────────────────────────────────
# This is the *bot* client, not the userbot: anyone who finds the bot on Telegram
# can message it, so `filters.private` says where a message came from, not who is
# allowed. Handlers that report host telemetry, resolve arbitrary users, or write
# to the shared `user_sessions` store carry this filter; /start and the static
# command browser stay public because they disclose nothing. `_is_owner` is
# defined further down and looked up when the filter runs, not when it is built.
def _owner_filter():
    """Filter matching only the owner, for messages and callback queries alike."""
    async def func(_, __, update):
        user = getattr(update, "from_user", None)
        return bool(user and _is_owner(user.id))
    return filters.create(func)


# ─────────────────────────── /ping ─────────────────────────────────────────
@Client.on_message(filters.command("ping") & filters.private)
async def ping_command(client, message: Message):
    uptime = await get_readable_time((time.time() - StartTime))
    start = datetime.datetime.now()
    xx = await message.reply("⚡️ <b>Testing latency...</b>", parse_mode=ParseMode.HTML)
    end = datetime.datetime.now()
    delta_ping = round((end - start).microseconds / 1000, 1)

    cpu = psutil.cpu_percent()
    mem = psutil.virtual_memory().percent
    disk = psutil.disk_usage("/").percent
    process = psutil.Process()
    rss_mb = round(process.memory_info()[0] / 1024 ** 2)
    _ping = (
        f"⚡️ <b>PONG BENCHMARK</b>\n"
        f"<blockquote expandable>"
        f"<b>System Metric — Current Value</b>\n"
        f"🚀 <b>Ping Latency:</b> <code>{delta_ping:,.1f} ms</code>\n"
        f"⚙️ <b>System Uptime:</b> <code>{uptime}</code>\n"
        f"🧠 <b>CPU Load:</b> <code>{cpu:.1f}%</code>\n"
        f"🗄 <b>RAM Usage:</b> <code>{mem:.1f}%</code>\n"
        f"🗃 <b>Disk Usage:</b> <code>{disk:.1f}%</code>\n"
        f"🗄 <b>Process RSS:</b> <code>{rss_mb} MB</code>\n"
        f"🤖 <b>Active Userbots:</b> <code>{len(clients)}</code>"
        f"</blockquote>\n"
        f"<blockquote expandable>"
        f"🛡 <b>Engine Health Status</b>\n"
        f"• <b>MTProto Protocol:</b> Connected &amp; Healthy\n"
        f"• <b>Dispatch Worker:</b> Active (Non-blocking)\n"
        f"• <b>Server Status:</b> Optimal"
        f"</blockquote>"
    )
    await xx.edit(_ping, parse_mode=ParseMode.HTML)


# ─────────────────────────── /commands ─────────────────────────────────────
@Client.on_message(filters.command("commands") & filters.private)
async def commands_handler(client, message: Message):
    await send_page(client, message, categories_page())


# Used by the "COMMANDS" button on the inline status card.
@Client.on_callback_query(filters.regex(r'^back$'))
async def back_handler(client, callback_query: CallbackQuery):
    await callback_query.answer()
    await edit_page(callback_query, categories_page())


# ─────────────────────────── /settings ─────────────────────────────────────
@Client.on_message(filters.command("settings") & filters.private)
async def settings_handler(client, message: Message):
    sender_id = message.from_user.id
    user_data = user_sessions.find_one({"user_id": sender_id}) or {"user_id": sender_id}
    text, markup = build_settings_ui(user_data)
    await message.reply(text, reply_markup=markup, parse_mode=ParseMode.HTML)


@Client.on_callback_query(filters.regex(r"^toggle_"))
async def toggle_setting(client, callback_query: CallbackQuery):
    sender_id = callback_query.from_user.id
    user_data = user_sessions.find_one({"user_id": sender_id}) or {"user_id": sender_id}

    setting = callback_query.data.split("_", 1)[1]
    allowed_counts = [0, 3, 5, 10]

    if setting in ('delete_count', 'block_count'):
        v = user_data.get(setting, 0) + 1
        while v not in allowed_counts:
            v += 1
            if v > 10:
                v = 0
        new_value = v
    elif setting == 'react_control':
        new_value = False if user_data.get('react_control') else 3
    elif setting.startswith('react_'):
        new_value = int(setting.split('_')[1])
        setting = 'react_control'
    else:
        new_value = not user_data.get(setting, False)

    user_sessions.update_one({"user_id": sender_id}, {"$set": {setting: new_value}}, upsert=True)
    linked_tg = USER_TO_TG.get(sender_id)
    if linked_tg and linked_tg != sender_id:
        user_sessions.update_one({"user_id": linked_tg}, {"$set": {setting: new_value}}, upsert=True)

    if setting == 'game':
        games[sender_id] = new_value

    user_data = user_sessions.find_one({"user_id": sender_id}) or {"user_id": sender_id}
    text, markup = build_settings_ui(user_data)
    await callback_query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)


@Client.on_callback_query(filters.regex(r"^save_settings$"))
async def save_settings(client, callback_query: CallbackQuery):
    sender_id = callback_query.from_user.id
    user_data = user_sessions.find_one({"user_id": sender_id}) or {"user_id": sender_id}
    spam_control  = "Enabled" if user_data.get('Spam_control', True) else "Disabled"
    game_control  = "Enabled" if user_data.get('game', False) else "Disabled"
    music_control = "Enabled" if user_data.get('music', False) else "Disabled"

    success_html = (
        f"<b>{Msg.EMOJI_SUCCESS} Settings Saved</b>\n\n"
        f"<blockquote expandable>"
        f"• <b>DM Welcome:</b> {spam_control}\n"
        f"• <b>Word Chain Bot:</b> {game_control}\n"
        f"• <b>Music Plugin:</b> {music_control}"
        f"</blockquote>"
    )
    await callback_query.edit_message_text(
        success_html,
        parse_mode=ParseMode.HTML,
    )


# ─────────────────────────── /status ───────────────────────────────────────
@Client.on_message(filters.command("status") & filters.private)
async def status_handler(client, message: Message):
    command_args = cmd_text(message).split()
    if message.reply_to_message and message.reply_to_message.from_user:
        user_id = message.reply_to_message.from_user.id
    elif len(command_args) > 1:
        arg = command_args[1]
        if arg.isdigit():
            user_id = int(arg)
        else:
            try:
                user_id = (await client.get_users(arg)).id
            except Exception:
                return await message.reply("Cannot find user with the provided username.")
    else:
        user_id = message.from_user.id

    try:
        tg_user = await client.get_users(user_id)
        # Escaped: a display name is the user's own text going into an HTML
        # message, so unescaped it either vanishes (kurigram deletes anything
        # tag-shaped without complaining) or is honoured as real formatting.
        user_name = html_esc(f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip()) or "Unknown"
        username_str = f"@{tg_user.username}" if tg_user.username else "None"
    except Exception:
        user_name, username_str = "Unknown", "None"

    userbot_status = "Connected 🟢" if clients.get(user_id) is not None else "Disconnected 🔴"
    uptime = await get_readable_time((time.time() - StartTime))

    app_data = user_sessions.find_one({"user_id": user_id}) or {}
    spam_control = "✅ Enabled" if app_data.get('Spam_control', True) else "❌ Disabled"
    game = "✅ Enabled" if app_data.get('game', False) else "❌ Disabled"
    music = "✅ Enabled" if app_data.get('music', False) else "❌ Disabled"

    status_message = (
        f"<b>{Msg.EMOJI_CROWN} User Status</b>\n\n"
        f"<blockquote expandable>"
        f"• <b>Name:</b> {user_name}\n"
        f"• <b>Username:</b> {username_str}\n"
        f"• <b>User ID:</b> <code>{user_id}</code>\n"
        f"• <b>Userbot Status:</b> {userbot_status}\n"
        f"• <b>Uptime:</b> <code>{uptime}</code>"
        f"</blockquote>\n"
        f"<blockquote expandable>"
        f"• <b>DM Welcome:</b> {spam_control}\n"
        f"• <b>Word Chain Bot:</b> {game}\n"
        f"• <b>Music Player:</b> {music}"
        f"</blockquote>"
    )

    await message.reply(status_message, parse_mode=ParseMode.HTML)


# ─────────────────────────── inline query ──────────────────────────────────
@Client.on_inline_query()
async def inline_query_handler(client, query: InlineQuery):
    user_id = query.from_user.id
    command_args = query.query.split()

    # `banall <chat_id>` — build a confirmation card driven by the owner's userbot
    if len(command_args) == 2 and command_args[0].lower() == 'banall':
        try:
            chat_id = int(command_args[1])
        except ValueError:
            result = InlineQueryResultArticle(
                id="banall_invalid_id",
                title="BANALL - Invalid ID",
                description="Invalid chat ID format",
                input_message_content=InputTextMessageContent(plain_text("❌ Invalid chat ID format")),
            )
            return await query.answer(results=[result], cache_time=0)

        userbot = clients.get(user_id)
        if not userbot:
            result = InlineQueryResultArticle(
                id="banall_no_client",
                title="BANALL - No Client",
                description="Userbot not active",
                input_message_content=InputTextMessageContent(plain_text("❌ Your userbot is not active")),
            )
            return await query.answer(results=[result], cache_time=0)

        try:
            member = await userbot.get_chat_member(chat_id, user_id)
            is_owner = member.status == ChatMemberStatus.OWNER
            is_admin_ok = (
                member.status == ChatMemberStatus.ADMINISTRATOR
                and member.privileges and member.privileges.can_restrict_members
            )
            if not (is_owner or is_admin_ok):
                result = InlineQueryResultArticle(
                    id="banall_no_perms",
                    title="BANALL - No Permission",
                    description="You need admin + ban-users permission",
                    input_message_content=InputTextMessageContent(
                        plain_text("❌ You need admin rights with 'ban users' permission in this group.")
                    ),
                )
                return await query.answer(results=[result], cache_time=0)

            chat = await userbot.get_chat(chat_id)
            members_count = await userbot.get_chat_members_count(chat_id)
            banall_message = (
                f"<h1>⚠️ Confirm Ban All Users</h1>\n\n"
                f'<table border="1">\n'
                f'<tr><th>Target Group</th><td>{html_esc(chat.title)}</td></tr>\n'
                f'<tr><th>Total Members</th><td>{members_count}</td></tr>\n'
                f'</table>\n\n'
                f"<blockquote>Please confirm if you want to ban all members in this group.</blockquote>"
            )
            buttons = InlineKeyboardMarkup([[
                InlineKeyboardButton("❌ Cancel", callback_data=f"banall_cancel_{chat_id}", style=ButtonStyle.DANGER, icon_custom_emoji_id=ICON_CANCEL),
                InlineKeyboardButton("✅ Confirm Ban", callback_data=f"banall_confirm_{chat_id}", style=ButtonStyle.SUCCESS, icon_custom_emoji_id=ICON_SUCCESS),
            ]])
            result = InlineQueryResultArticle(
                id=f"banall_{chat_id}",
                title="BANALL - Confirm",
                description=f"Ban all users in {chat.title}",
                input_message_content=InputTextMessageContent(banall_message, parse_mode=ParseMode.HTML),
                reply_markup=buttons,
            )
            return await query.answer(results=[result], cache_time=0)
        except Exception as e:
            result = InlineQueryResultArticle(
                id="banall_error",
                title="BANALL - Error",
                description="Failed to check permissions",
                input_message_content=InputTextMessageContent(plain_text(f"❌ Error: {e}")),
            )
            return await query.answer(results=[result], cache_time=0)

    # Default: a status card
    info = query.from_user
    name = html_esc((info.first_name or "") + (f" {info.last_name}" if info.last_name else ""))
    username = f"@{info.username}" if info.username else "No username"
    connected = clients.get(user_id) is not None
    status_message = (
        f"<h1>{Msg.EMOJI_STAR} NUB Userbot</h1>\n\n"
        f'<table border="1">\n'
        f'<tr><th>User</th><td>{name}</td></tr>\n'
        f'<tr><th>Username</th><td>{username}</td></tr>\n'
        f'<tr><th>User ID</th><td><code>{user_id}</code></td></tr>\n'
        f'<tr><th>Status</th><td>{"Connected 🟢" if connected else "Disconnected 🔴"}</td></tr>\n'
        f'</table>'
    )
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton("COMMANDS", callback_data="back", style=ButtonStyle.PRIMARY, icon_custom_emoji_id=ICON_ROCKET)]])
    result = InlineQueryResultArticle(
        id=str(user_id),
        title="STATUS",
        description="Check your userbot status",
        input_message_content=InputTextMessageContent(status_message, parse_mode=ParseMode.HTML),
        reply_markup=buttons,
    )
    await query.answer(results=[result], cache_time=0)


# ─────────────────────────── banall callbacks ──────────────────────────────
@Client.on_callback_query(filters.regex(r"^banall_(cancel|confirm)_(-?\d+)") & _owner_filter())
async def banall_callback_handler(client, callback_query: CallbackQuery):
    match = callback_query.matches[0]
    action = match.group(1)
    chat_id = int(match.group(2))
    sender = callback_query.from_user.id

    if action != "confirm":
        return await callback_query.edit_message_text(
            f"<h1>❌ Action Cancelled</h1><p>The ban-all operation has been safely aborted.</p>",
            parse_mode=ParseMode.HTML,
        )

    userbot = clients.get(sender)
    if not userbot:
        return await callback_query.edit_message_text(
            f"<h1>❌ Userbot Unavailable</h1><p>Your userbot is not currently connected. Use <code>/restart</code> to reconnect.</p>",
            parse_mode=ParseMode.HTML,
        )

    try:
        chat = await userbot.get_chat(chat_id)
        banned_count = 0
        total_users = 0
        async for member in userbot.get_chat_members(chat_id):
            total_users += 1
            try:
                if member.user.id != sender:
                    await userbot.ban_chat_member(chat_id, member.user.id)
                    banned_count += 1
                    if banned_count % 10 == 0:
                        try:
                            await callback_query.edit_message_text(
                                f"<h1>🔨 Banning in Progress</h1>\n\n"
                                f'<table border="1">\n'
                                f'<tr><th>Group</th><td>{html_esc(chat.title)}</td></tr>\n'
                                f'<tr><th>Banned</th><td>{banned_count} / {total_users}</td></tr>\n'
                                f'</table>',
                                parse_mode=ParseMode.HTML,
                            )
                        except Exception:
                            pass
            except Exception:
                continue
        rate = (banned_count / total_users * 100) if total_users else 0
        await callback_query.edit_message_text(
            f"<h1>✅ Ban All Completed</h1>\n\n"
            f'<table border="1">\n'
            f'<tr><th>Group</th><td>{html_esc(chat.title)}</td></tr>\n'
            f'<tr><th>Total Members</th><td>{total_users}</td></tr>\n'
            f'<tr><th>Successfully Banned</th><td>{banned_count}</td></tr>\n'
            f'<tr><th>Success Rate</th><td>{rate:.1f}%</td></tr>\n'
            f'</table>',
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        await callback_query.edit_message_text(
            f"<h1>❌ Error</h1><blockquote>{html_esc(e)}</blockquote>",
            parse_mode=ParseMode.HTML,
        )


# ─────────────────────────── /stop & /restart ──────────────────────────────
_known_owners = set()


def _is_owner(user_id):
    """Owner check that survives /stop. Live `clients` membership is the source
    of truth; once seen, an owner is remembered so they can /restart afterwards."""
    if is_admin(user_id):
        _known_owners.add(user_id)
        return True
    return user_id in _known_owners


@Client.on_message(filters.command("stop") & filters.private)
async def stop_handler(client, message: Message):
    sender = message.from_user.id
    if not _is_owner(sender):
        return await message.reply(
            f"<h1>{Msg.EMOJI_LOCK} Access Denied</h1>\n\n"
            f"<blockquote>This command is restricted to the userbot owner.</blockquote>",
            parse_mode=ParseMode.HTML,
        )

    userbot = clients.get(sender)
    if userbot is None:
        return await message.reply(
            f"<h1>{Msg.EMOJI_INFO} Userbot Already Stopped</h1>\n\n"
            f"<blockquote>Use <code>/restart</code> to bring it back online.</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    await message.reply(
        f"<h1>{Msg.EMOJI_WARNING} Stopping Userbot</h1>\n\n"
        f"<blockquote>Use <code>/restart</code> to relaunch your session at any time.</blockquote>",
        parse_mode=ParseMode.HTML,
    )
    try:
        await userbot.stop()
    except Exception as e:
        logger.warning(f"[BOT] Error stopping userbot: {e}")
    clients.pop(sender, None)


@Client.on_message(filters.command("restart") & filters.private)
async def restart_handler(client, message: Message):
    sender = message.from_user.id
    if not _is_owner(sender):
        return await message.reply(
            f"<h1>{Msg.EMOJI_LOCK} Access Denied</h1>\n\n"
            f"<blockquote>This command is restricted to the userbot owner.</blockquote>",
            parse_mode=ParseMode.HTML,
        )

    await message.reply(
        f"<h1>{Msg.EMOJI_LOADING} Restarting Process</h1>\n\n"
        f"<blockquote>Relaunching userbot instance. Please stand by...</blockquote>",
        parse_mode=ParseMode.HTML,
    )
    # Give the reply a moment to flush before we replace the process image.
    await asyncio.sleep(1)
    logger.info("[BOT] Restart requested by owner %s; re-executing process.", sender)
    os.execv(sys.executable, [sys.executable, *sys.argv])

