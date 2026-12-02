import asyncio
import html
import logging

from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import MAX_TAG_DELAY, MIN_TAG_DELAY, OWNER_IDS, USER_TO_TG, clients
from tools import spam_chats
from utils.multi_user import (
    OWNER_STATES,
    delete_user_account,
    get_all_active_accounts,
    get_all_bot_user_ids,
    get_deployer_stats,
    get_global_settings,
    set_allow_all_custom_delay,
    set_global_delay,
    set_user_delay_permission,
    stop_userbot_session,
)

logger = logging.getLogger("userbot.owner")


def is_deployer_owner(user_id: int) -> bool:
    if user_id in OWNER_IDS:
        return True
    if clients and user_id in clients:
        return True
    return False


def _owner_menu() -> InlineKeyboardMarkup:
    settings = get_global_settings()
    delay = settings["tag_delay"]
    allow_all = settings["allow_all_custom_delay"]
    delay_str = int(delay) if float(delay).is_integer() else delay
    toggle_label = "🔓 Custom Delay (All): ON" if allow_all else "🔒 Custom Delay (All): OFF"

    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"⏱️ Global Delay ({delay_str}s) [5-60s]",
                    callback_data="owner_set_delay",
                    style=ButtonStyle.PRIMARY,
                )
            ],
            [
                InlineKeyboardButton(
                    toggle_label,
                    callback_data="owner_toggle_all_delay",
                    style=ButtonStyle.SUCCESS if allow_all else ButtonStyle.DANGER,
                )
            ],
            [
                InlineKeyboardButton("✅ Grant User Delay", callback_data="owner_grant_delay", style=ButtonStyle.SUCCESS),
                InlineKeyboardButton("🚫 Revoke User Delay", callback_data="owner_revoke_delay", style=ButtonStyle.DANGER),
            ],
            [InlineKeyboardButton("📢 Broadcast Message", callback_data="owner_broadcast", style=ButtonStyle.PRIMARY)],
            [
                InlineKeyboardButton("📊 Bot Stats", callback_data="owner_stats"),
                InlineKeyboardButton("👥 Active Sessions", callback_data="owner_sessions"),
            ],
            [
                InlineKeyboardButton("🛑 Stop All TagAlls", callback_data="owner_stop_all", style=ButtonStyle.DANGER),
                InlineKeyboardButton("🔌 Disconnect User", callback_data="owner_kick_user", style=ButtonStyle.DANGER),
            ],
        ]
    )


async def send_owner_panel(message: Message) -> None:
    stats = get_deployer_stats()
    delay = stats["global_delay"]
    delay_str = int(delay) if float(delay).is_integer() else delay
    text = (
        "👑 <b>OWNER CONTROL PANEL</b>\n"
        "<blockquote expandable>"
        f"• <b>Global TagAll Delay:</b> <code>{delay_str}s</code> (Range: <code>{int(MIN_TAG_DELAY)}–{int(MAX_TAG_DELAY)}s</code>)\n"
        f"• <b>Custom Delay (All Users):</b> <code>{'Enabled' if stats['allow_all_custom_delay'] else 'Disabled'}</code>\n"
        f"• <b>Bot Users:</b> <code>{stats['total_bot_users']}</code>\n"
        f"• <b>Active Userbots:</b> <code>{stats['running_clients']}</code>\n"
        f"• <b>Active TagAll Chats:</b> <code>{len(spam_chats)}</code>"
        "</blockquote>"
    )
    await message.reply_text(text, reply_markup=_owner_menu(), parse_mode=ParseMode.HTML)


@Client.on_message(filters.private & filters.command("owner"))
async def owner_cmd(client: Client, message: Message) -> None:
    if not is_deployer_owner(message.from_user.id):
        await message.reply_text("⛔ This command is restricted to the bot owner.")
        return
    OWNER_STATES.pop(message.from_user.id, None)
    await send_owner_panel(message)


@Client.on_callback_query(filters.regex(r"^owner_"))
async def owner_callbacks(client: Client, query: CallbackQuery) -> None:
    user_id = query.from_user.id
    if not is_deployer_owner(user_id):
        await query.answer("⛔ Owner only!", show_alert=True)
        return

    data = query.data

    if data == "owner_panel":
        OWNER_STATES.pop(user_id, None)
        await send_owner_panel(query.message)
        await query.answer()

    elif data == "owner_set_delay":
        OWNER_STATES[user_id] = "awaiting_global_delay"
        await query.message.reply_text(
            f"⏱️ <b>Set Global TagAll Delay</b>\n"
            f"Send a number between <b>{int(MIN_TAG_DELAY)}</b> and <b>{int(MAX_TAG_DELAY)}</b> seconds.\n"
            "Send <code>/cancel</code> to abort.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "owner_toggle_all_delay":
        settings = get_global_settings()
        new_val = not settings["allow_all_custom_delay"]
        set_allow_all_custom_delay(new_val)
        await query.message.edit_reply_markup(reply_markup=_owner_menu())
        await query.answer(f"Custom delay for all users: {'ON' if new_val else 'OFF'}", show_alert=True)

    elif data == "owner_grant_delay":
        OWNER_STATES[user_id] = "awaiting_grant_delay"
        await query.message.reply_text(
            "✅ <b>Grant Custom Delay Access</b>\nSend the Telegram <b>User ID</b> to allow.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "owner_revoke_delay":
        OWNER_STATES[user_id] = "awaiting_revoke_delay"
        await query.message.reply_text(
            "🚫 <b>Revoke Custom Delay Access</b>\nSend the Telegram <b>User ID</b> to revoke.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "owner_broadcast":
        OWNER_STATES[user_id] = "awaiting_broadcast"
        await query.message.reply_text(
            "📢 <b>Broadcast Message</b>\nSend any message (text, photo, video, document) to broadcast.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "owner_stats":
        stats = get_deployer_stats()
        delay_str = int(stats["global_delay"]) if float(stats["global_delay"]).is_integer() else stats["global_delay"]
        await query.message.reply_text(
            "📊 <b>DETAILED BOT STATISTICS</b>\n"
            "<blockquote expandable>"
            f"• <b>Total Bot Users:</b> <code>{stats['total_bot_users']}</code>\n"
            f"• <b>Saved Userbot Accounts:</b> <code>{stats['total_sessions']}</code>\n"
            f"• <b>Running Userbots:</b> <code>{stats['running_clients']}</code>\n"
            f"• <b>Global Delay:</b> <code>{delay_str}s</code>\n"
            f"• <b>Custom Delay (All):</b> <code>{'ON' if stats['allow_all_custom_delay'] else 'OFF'}</code>"
            "</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "owner_sessions":
        sessions = get_all_active_accounts()
        if not sessions:
            await query.message.reply_text("ℹ️ No active userbot sessions right now.")
            await query.answer()
            return

        lines = ["👥 <b>ACTIVE USERBOT SESSIONS</b>\n<blockquote expandable>"]
        for s in sessions[:30]:
            uid = s["user_id"]
            fname = html.escape(s.get("first_name", "User"))
            uname = f"@{html.escape(s['username'])}" if s.get("username") else "N/A"
            tg_id = USER_TO_TG.get(uid) or s.get("tg_account_id")
            running = "🟢" if (tg_id and tg_id in clients) else "🔴"
            cdelay = f"{s['custom_delay']}s" if s.get("custom_delay") else "Global"
            perm = "🔓" if s.get("can_set_delay") else "🔒"
            lines.append(f"{running} <code>{uid}</code> | {fname} ({uname}) | Delay: {cdelay} {perm}")

        if len(sessions) > 30:
            lines.append(f"\n...and {len(sessions) - 30} more.")
        lines.append("</blockquote>")
        await query.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)
        await query.answer()

    elif data == "owner_stop_all":
        count = len(spam_chats)
        spam_chats.clear()
        await query.answer(f"🛑 Stopped {count} active tagall chat(s).", show_alert=True)

    elif data == "owner_kick_user":
        OWNER_STATES[user_id] = "awaiting_kick_user"
        await query.message.reply_text(
            "🔌 <b>Disconnect User Session</b>\nSend the Telegram <b>User ID</b> to stop and remove.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()


@Client.on_message(
    filters.private
    & ~filters.command(["start", "login", "logout", "cancel", "delay", "owner", "commands", "settings", "status", "ping"]),
    group=1,
)
async def owner_input_handler(client: Client, message: Message) -> None:
    user_id = message.from_user.id
    state = OWNER_STATES.get(user_id)
    if not state or not is_deployer_owner(user_id):
        return

    if state == "awaiting_broadcast":
        OWNER_STATES.pop(user_id, None)
        user_ids = get_all_bot_user_ids()
        if not user_ids:
            await message.reply_text("ℹ️ No bot users found to broadcast to.")
            return

        progress = await message.reply_text(f"📢 Broadcasting to <code>{len(user_ids)}</code> users...", parse_mode=ParseMode.HTML)
        sent, failed = 0, 0
        for uid in user_ids:
            try:
                await message.copy(chat_id=uid)
                sent += 1
                await asyncio.sleep(0.05)
            except FloodWait as e:
                await asyncio.sleep(int(e.value) + 1)
                try:
                    await message.copy(chat_id=uid)
                    sent += 1
                except Exception:
                    failed += 1
            except Exception:
                failed += 1

        await progress.edit_text(
            "✅ <b>Broadcast Complete!</b>\n"
            "<blockquote expandable>"
            f"• <b>Delivered:</b> <code>{sent}</code>\n"
            f"• <b>Failed/Blocked:</b> <code>{failed}</code>"
            "</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return

    if not message.text:
        await message.reply_text("❌ Please send a valid text value or <code>/cancel</code>.", parse_mode=ParseMode.HTML)
        return

    text = message.text.strip()

    if state == "awaiting_global_delay":
        try:
            val = float(text)
        except ValueError:
            await message.reply_text("❌ Invalid number. Enter a value between 5 and 60.")
            return

        if val < MIN_TAG_DELAY or val > MAX_TAG_DELAY:
            await message.reply_text(
                f"❌ Delay must be between <b>{int(MIN_TAG_DELAY)}</b> and <b>{int(MAX_TAG_DELAY)}</b> seconds.",
                parse_mode=ParseMode.HTML,
            )
            return

        saved = set_global_delay(val)
        OWNER_STATES.pop(user_id, None)
        delay_str = int(saved) if saved.is_integer() else saved
        await message.reply_text(
            f"✅ Global TagAll delay updated to <b>{delay_str} seconds</b> across all accounts!",
            reply_markup=_owner_menu(),
            parse_mode=ParseMode.HTML,
        )

    elif state in ("awaiting_grant_delay", "awaiting_revoke_delay"):
        if not text.isdigit():
            await message.reply_text("❌ Please send a valid numeric Telegram User ID.")
            return
        target_id = int(text)
        allowed = state == "awaiting_grant_delay"
        found = set_user_delay_permission(target_id, allowed)
        OWNER_STATES.pop(user_id, None)
        if not found:
            await message.reply_text(
                f"⚠️ User <code>{target_id}</code> has not logged in yet.",
                reply_markup=_owner_menu(),
                parse_mode=ParseMode.HTML,
            )
        else:
            action = "granted to" if allowed else "revoked from"
            await message.reply_text(
                f"✅ Custom delay access {action} user <code>{target_id}</code>.",
                reply_markup=_owner_menu(),
                parse_mode=ParseMode.HTML,
            )

    elif state == "awaiting_kick_user":
        if not text.isdigit():
            await message.reply_text("❌ Please send a valid numeric Telegram User ID.")
            return
        target_id = int(text)
        await stop_userbot_session(target_id)
        delete_user_account(target_id)
        OWNER_STATES.pop(user_id, None)
        await message.reply_text(
            f"🔌 Stopped and removed session for user <code>{target_id}</code>.",
            reply_markup=_owner_menu(),
            parse_mode=ParseMode.HTML,
        )
