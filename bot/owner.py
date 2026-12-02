import asyncio
import logging
from typing import Dict

from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import MAX_TAG_DELAY, MIN_TAG_DELAY, OWNER_IDS
from database.mongo import (
    delete_user_session,
    get_all_active_sessions,
    get_all_bot_user_ids,
    get_bot_stats,
    get_global_settings,
    set_allow_all_custom_delay,
    set_global_delay,
    set_user_delay_permission,
)
from userbot.manager import UserbotManager
from userbot.tagall import ACTIVE_TAGALL_TASKS

logger = logging.getLogger(__name__)

# Tracks owner panel input state: user_id -> action string
OWNER_STATES: Dict[int, str] = {}


def is_owner(user_id: int) -> bool:
    return user_id in OWNER_IDS


async def _owner_menu() -> InlineKeyboardMarkup:
    settings = await get_global_settings()
    delay = settings["tag_delay"]
    allow_all = settings["allow_all_custom_delay"]
    delay_str = int(delay) if float(delay).is_integer() else delay
    toggle_label = "🔓 Custom Delay (All Users): ON" if allow_all else "🔒 Custom Delay (All Users): OFF"

    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"⏱️ Global Delay ({delay_str}s) [5-60s]", callback_data="owner_set_delay")],
            [InlineKeyboardButton(toggle_label, callback_data="owner_toggle_all_delay")],
            [
                InlineKeyboardButton("✅ Grant User Delay", callback_data="owner_grant_delay"),
                InlineKeyboardButton("🚫 Revoke User Delay", callback_data="owner_revoke_delay"),
            ],
            [InlineKeyboardButton("📢 Broadcast Message", callback_data="owner_broadcast")],
            [
                InlineKeyboardButton("📊 Bot Stats", callback_data="owner_stats"),
                InlineKeyboardButton("👥 Active Sessions", callback_data="owner_sessions"),
            ],
            [
                InlineKeyboardButton("🛑 Stop All TagAlls", callback_data="owner_stop_all"),
                InlineKeyboardButton("🔌 Disconnect User", callback_data="owner_kick_user"),
            ],
            [InlineKeyboardButton("🔙 Back to Main Menu", callback_data="back_main")],
        ]
    )


async def send_owner_panel(message: Message) -> None:
    stats = await get_bot_stats()
    delay = stats["global_delay"]
    delay_str = int(delay) if float(delay).is_integer() else delay
    text = (
        "👑 **Owner Control Panel**\n\n"
        f"• **Global Delay:** `{delay_str}s` (Allowed: `{int(MIN_TAG_DELAY)}–{int(MAX_TAG_DELAY)}s`)\n"
        f"• **Custom Delay for All:** `{'Enabled' if stats['allow_all_custom_delay'] else 'Disabled'}`\n"
        f"• **Bot Users:** `{stats['total_bot_users']}` | **Active Userbots:** `{stats['active_sessions']}`\n"
        f"• **Active TagAll Tasks:** `{len(ACTIVE_TAGALL_TASKS)}`"
    )
    await message.reply_text(text, reply_markup=await _owner_menu())


def register_owner_handlers(bot: Client, manager: UserbotManager) -> None:
    @bot.on_message(filters.private & filters.command("owner"))
    async def owner_cmd(client: Client, message: Message) -> None:
        if not is_owner(message.from_user.id):
            await message.reply_text("⛔ This command is restricted to the bot owner.")
            return
        OWNER_STATES.pop(message.from_user.id, None)
        await send_owner_panel(message)

    @bot.on_callback_query(filters.regex(r"^owner_"))
    async def owner_callbacks(client: Client, query: CallbackQuery) -> None:
        user_id = query.from_user.id
        if not is_owner(user_id):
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
                f"⏱️ **Set Global Tag Delay**\n\n"
                f"Send a number between **{int(MIN_TAG_DELAY)}** and **{int(MAX_TAG_DELAY)}** seconds "
                f"(e.g., `5`, `10`, `30`).\n"
                f"Send `/cancel` to abort."
            )
            await query.answer()

        elif data == "owner_toggle_all_delay":
            settings = await get_global_settings()
            new_val = not settings["allow_all_custom_delay"]
            await set_allow_all_custom_delay(new_val)
            await query.message.edit_reply_markup(reply_markup=await _owner_menu())
            await query.answer(
                f"Custom delay for all users: {'ON' if new_val else 'OFF'}",
                show_alert=True,
            )

        elif data == "owner_grant_delay":
            OWNER_STATES[user_id] = "awaiting_grant_delay"
            await query.message.reply_text(
                "✅ **Grant Custom Delay Access**\n\n"
                "Send the Telegram **User ID** to allow setting their own 5–60s delay.\n"
                "Send `/cancel` to abort."
            )
            await query.answer()

        elif data == "owner_revoke_delay":
            OWNER_STATES[user_id] = "awaiting_revoke_delay"
            await query.message.reply_text(
                "🚫 **Revoke Custom Delay Access**\n\n"
                "Send the Telegram **User ID** to revoke their custom delay permission.\n"
                "Send `/cancel` to abort."
            )
            await query.answer()

        elif data == "owner_broadcast":
            OWNER_STATES[user_id] = "awaiting_broadcast"
            await query.message.reply_text(
                "📢 **Broadcast Message**\n\n"
                "Send the message (text, photo, video, or document) you want to broadcast to all bot users.\n"
                "Send `/cancel` to abort."
            )
            await query.answer()

        elif data == "owner_stats":
            stats = await get_bot_stats()
            delay_str = int(stats["global_delay"]) if float(stats["global_delay"]).is_integer() else stats["global_delay"]
            await query.message.reply_text(
                "📊 **Detailed Bot Statistics**\n\n"
                f"• Total Bot Users: `{stats['total_bot_users']}`\n"
                f"• Total Saved Sessions: `{stats['total_sessions']}`\n"
                f"• Active Running Userbots: `{stats['active_sessions']}`\n"
                f"• Total TagAll Runs: `{stats['total_runs']}`\n"
                f"• Total Members Tagged: `{stats['total_tagged']}`\n"
                f"• Global Delay: `{delay_str}s`\n"
                f"• Custom Delay for All: `{'ON' if stats['allow_all_custom_delay'] else 'OFF'}`"
            )
            await query.answer()

        elif data == "owner_sessions":
            sessions = await get_all_active_sessions()
            if not sessions:
                await query.message.reply_text("ℹ️ No active userbot sessions right now.")
                await query.answer()
                return

            lines = ["👥 **Active Userbot Sessions:**\n"]
            for s in sessions[:30]:
                uid = s["user_id"]
                uname = f"@{s['username']}" if s.get("username") else "N/A"
                running = "🟢" if manager.is_running(uid) else "🔴"
                cdelay = f"{s['custom_delay']}s" if s.get("custom_delay") else "Global"
                perm = "🔓" if s.get("can_set_delay") else "🔒"
                lines.append(f"{running} `{uid}` | {s.get('first_name', 'User')} ({uname}) | Delay: {cdelay} {perm}")

            if len(sessions) > 30:
                lines.append(f"\n...and {len(sessions) - 30} more.")
            await query.message.reply_text("\n".join(lines))
            await query.answer()

        elif data == "owner_stop_all":
            count = len(ACTIVE_TAGALL_TASKS)
            for event in list(ACTIVE_TAGALL_TASKS.values()):
                event.set()
            await query.answer(f"🛑 Signaled {count} active tagall task(s) to stop.", show_alert=True)

        elif data == "owner_kick_user":
            OWNER_STATES[user_id] = "awaiting_kick_user"
            await query.message.reply_text(
                "🔌 **Disconnect User Session**\n\n"
                "Send the Telegram **User ID** whose userbot session you want to stop and remove.\n"
                "Send `/cancel` to abort."
            )
            await query.answer()

    @bot.on_message(
        filters.private & ~filters.command(["start", "cancel", "status", "logout", "owner", "delay"]),
        group=0,
    )
    async def owner_input_handler(client: Client, message: Message) -> None:
        user_id = message.from_user.id
        state = OWNER_STATES.get(user_id)
        if not state or not is_owner(user_id):
            return

        if state == "awaiting_broadcast":
            OWNER_STATES.pop(user_id, None)
            user_ids = await get_all_bot_user_ids()
            if not user_ids:
                await message.reply_text("ℹ️ No bot users found to broadcast to.")
                return

            progress = await message.reply_text(f"📢 Broadcasting to `{len(user_ids)}` users...")
            sent = 0
            failed = 0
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
                f"✅ **Broadcast Complete!**\n\n"
                f"• Delivered: `{sent}`\n"
                f"• Failed/Blocked: `{failed}`"
            )
            return

        if not message.text:
            await message.reply_text("❌ Please send a valid text value or `/cancel`.")
            return

        text = message.text.strip()

        if state == "awaiting_global_delay":
            try:
                val = float(text)
            except ValueError:
                await message.reply_text("❌ Invalid number. Enter a value between 5 and 60 (e.g. `10`).")
                return

            if val < MIN_TAG_DELAY or val > MAX_TAG_DELAY:
                await message.reply_text(
                    f"❌ Delay must be between **{int(MIN_TAG_DELAY)}** and **{int(MAX_TAG_DELAY)}** seconds."
                )
                return

            saved = await set_global_delay(val)
            OWNER_STATES.pop(user_id, None)
            delay_str = int(saved) if saved.is_integer() else saved
            await message.reply_text(
                f"✅ Global tag delay updated to **{delay_str} seconds** across all accounts!",
                reply_markup=await _owner_menu(),
            )

        elif state in ("awaiting_grant_delay", "awaiting_revoke_delay"):
            if not text.isdigit():
                await message.reply_text("❌ Please send a valid numeric Telegram User ID.")
                return
            target_id = int(text)
            allowed = state == "awaiting_grant_delay"
            found = await set_user_delay_permission(target_id, allowed)
            OWNER_STATES.pop(user_id, None)
            if not found:
                await message.reply_text(
                    f"⚠️ User `{target_id}` has not logged in yet. Ask them to log in first.",
                    reply_markup=await _owner_menu(),
                )
            else:
                action = "granted to" if allowed else "revoked from"
                await message.reply_text(
                    f"✅ Custom delay access {action} user `{target_id}`.",
                    reply_markup=await _owner_menu(),
                )

        elif state == "awaiting_kick_user":
            if not text.isdigit():
                await message.reply_text("❌ Please send a valid numeric Telegram User ID.")
                return
            target_id = int(text)
            await manager.stop_userbot(target_id)
            await delete_user_session(target_id)
            OWNER_STATES.pop(user_id, None)
            await message.reply_text(
                f"🔌 Stopped and removed session for user `{target_id}`.",
                reply_markup=await _owner_menu(),
            )
