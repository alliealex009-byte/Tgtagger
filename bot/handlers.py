import logging
import os
from typing import Any, Dict

from pyrogram import Client, filters
from pyrogram.errors import (
    ApiIdInvalid,
    BadRequest,
    PasswordHashInvalid,
    PhoneCodeExpired,
    PhoneCodeInvalid,
    PhoneNumberInvalid,
    SessionPasswordNeeded,
)
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.owner import OWNER_STATES, is_owner, send_owner_panel
from config import (
    API_ID,
    API_HASH,
    BOT_OWNER,
    MAX_TAG_DELAY,
    MIN_TAG_DELAY,
    WELCOME_IMAGE,
)
from database.mongo import (
    can_user_set_delay,
    delete_user_session,
    get_effective_delay,
    get_user_session,
    save_user_session,
    set_user_custom_delay,
    upsert_bot_user,
)
from userbot.manager import UserbotManager

logger = logging.getLogger(__name__)

# In-memory login / user input state per bot user_id
LOGIN_STATES: Dict[int, Dict[str, Any]] = {}


def _owner_url() -> str:
    handle = BOT_OWNER.lstrip("@")
    return f"https://t.me/{handle}"


async def _main_menu(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("📱 Login via Phone (OTP + 2FA)", callback_data="login_otp")],
        [InlineKeyboardButton("🔑 Login via Pyrogram Session", callback_data="login_session")],
        [
            InlineKeyboardButton("📊 My Status", callback_data="status"),
            InlineKeyboardButton("🚪 Logout", callback_data="logout"),
        ],
    ]
    if await can_user_set_delay(user_id):
        rows.append([InlineKeyboardButton("⏱️ Set My Tag Delay (5-60s)", callback_data="user_set_delay")])
    rows.append(
        [
            InlineKeyboardButton("❓ Help", callback_data="help"),
            InlineKeyboardButton(f"👑 Owner ({BOT_OWNER})", url=_owner_url()),
        ]
    )
    if is_owner(user_id):
        rows.append([InlineKeyboardButton("⚙️ Owner Panel", callback_data="owner_panel")])
    return InlineKeyboardMarkup(rows)


async def _cleanup_login_state(user_id: int) -> None:
    state = LOGIN_STATES.pop(user_id, None)
    if state and state.get("client"):
        try:
            await state["client"].disconnect()
        except Exception:
            pass


def register_bot_handlers(bot: Client, manager: UserbotManager) -> None:
    @bot.on_message(filters.private & filters.command("start"))
    async def start_cmd(client: Client, message: Message) -> None:
        user = message.from_user
        await _cleanup_login_state(user.id)
        OWNER_STATES.pop(user.id, None)
        await upsert_bot_user(user.id, user.first_name or "User", user.username)

        delay = await get_effective_delay(user.id)
        delay_str = int(delay) if float(delay).is_integer() else delay
        user_name = user.first_name or "there"

        welcome_caption = (
            f"👋 **Hello {user_name}, welcome to the TagAll Userbot Manager!**\n\n"
            "✨ **Multi-User Support:** Anyone can connect their own Telegram account independently and securely.\n\n"
            "🔐 **Login Options:**\n"
            "• **Phone Number + OTP (+ 2FA)**\n"
            "• **Pyrogram Session String**\n\n"
            "🚀 **How It Works:**\n"
            "Once logged in, go to any group and send:\n"
            "`/tagall Your message here`\n"
            f"Your account will tag every member **one by one** with a safe **{delay_str}s delay** between messages.\n\n"
            "🛡️ **Privacy & Control:** Only **you** (the account that logged in) can trigger `/tagall` or `/stoptag` on your session.\n\n"
            f"👑 **Bot Owner:** {BOT_OWNER}"
        )

        menu = await _main_menu(user.id)
        if WELCOME_IMAGE and (
            WELCOME_IMAGE.startswith(("http://", "https://")) or os.path.exists(WELCOME_IMAGE)
        ):
            try:
                await message.reply_photo(
                    photo=WELCOME_IMAGE,
                    caption=welcome_caption,
                    reply_markup=menu,
                )
                return
            except Exception as e:
                logger.warning(f"Failed to send welcome photo: {e}")

        await message.reply_text(welcome_caption, reply_markup=menu)

    @bot.on_message(filters.private & filters.command("cancel"))
    async def cancel_cmd(client: Client, message: Message) -> None:
        user_id = message.from_user.id
        had_state = user_id in LOGIN_STATES or user_id in OWNER_STATES
        await _cleanup_login_state(user_id)
        OWNER_STATES.pop(user_id, None)
        if had_state:
            await message.reply_text("❌ Action cancelled.", reply_markup=await _main_menu(user_id))
        else:
            await message.reply_text("ℹ️ Nothing active to cancel.")

    @bot.on_message(filters.private & filters.command("status"))
    async def status_cmd(client: Client, message: Message) -> None:
        await _send_status(message.from_user.id, message, manager)

    @bot.on_message(filters.private & filters.command("logout"))
    async def logout_cmd(client: Client, message: Message) -> None:
        await _perform_logout(message.from_user.id, message, manager)

    @bot.on_message(filters.private & filters.command("delay"))
    async def delay_cmd(client: Client, message: Message) -> None:
        user_id = message.from_user.id
        if not await can_user_set_delay(user_id):
            await message.reply_text(
                f"🔒 Custom delay is managed by the bot owner ({BOT_OWNER}).\n"
                f"Current delay for your account: `{await get_effective_delay(user_id)}s`"
            )
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            LOGIN_STATES[user_id] = {"step": "awaiting_user_delay"}
            await message.reply_text(
                f"⏱️ Send your desired delay in seconds between **{int(MIN_TAG_DELAY)}** and **{int(MAX_TAG_DELAY)}**."
            )
            return

        await _apply_user_delay(user_id, parts[1].strip(), message)

    @bot.on_callback_query(~filters.regex(r"^owner_"))
    async def callback_handler(client: Client, query: CallbackQuery) -> None:
        user_id = query.from_user.id
        data = query.data

        if data == "back_main":
            await _cleanup_login_state(user_id)
            OWNER_STATES.pop(user_id, None)
            await query.message.reply_text("🏠 **Main Menu**", reply_markup=await _main_menu(user_id))
            await query.answer()

        elif data == "login_session":
            await _cleanup_login_state(user_id)
            LOGIN_STATES[user_id] = {"step": "awaiting_session"}
            await query.message.reply_text(
                "🔑 **Pyrogram Session Login**\n\n"
                "Please send your **Pyrogram v2 Session String**.\n"
                "Send `/cancel` anytime to abort."
            )
            await query.answer()

        elif data == "login_otp":
            await _cleanup_login_state(user_id)
            LOGIN_STATES[user_id] = {"step": "awaiting_phone"}
            await query.message.reply_text(
                "📱 **Direct Login via OTP & 2FA**\n\n"
                "Please send your phone number in international format "
                "(e.g., `+919876543210`).\n"
                "Send `/cancel` anytime to abort."
            )
            await query.answer()

        elif data == "user_set_delay":
            if not await can_user_set_delay(user_id):
                await query.answer("🔒 Custom delay access is not enabled for your account.", show_alert=True)
                return
            await _cleanup_login_state(user_id)
            LOGIN_STATES[user_id] = {"step": "awaiting_user_delay"}
            await query.message.reply_text(
                f"⏱️ **Set Your Account Tag Delay**\n\n"
                f"Send a number between **{int(MIN_TAG_DELAY)}** and **{int(MAX_TAG_DELAY)}** seconds.\n"
                f"Send `/cancel` to abort."
            )
            await query.answer()

        elif data == "status":
            await _send_status(user_id, query.message, manager)
            await query.answer()

        elif data == "logout":
            await _perform_logout(user_id, query.message, manager)
            await query.answer()

        elif data == "help":
            delay = await get_effective_delay(user_id)
            delay_str = int(delay) if float(delay).is_integer() else delay
            await query.message.reply_text(
                "📖 **How to Use**\n\n"
                "1. Log in using **Phone + OTP/2FA** or a **Pyrogram Session String**.\n"
                "2. Open any Telegram group where your account is a member.\n"
                "3. Send `/tagall <your message>` (or reply to a message with `/tagall`).\n"
                f"4. Your account will tag every member one by one ({delay_str}s delay per message).\n"
                "5. Only **your own logged-in account** can trigger `/tagall`.\n"
                "6. Send `/stoptag` in the group to stop tagging early.\n\n"
                "**Bot Commands:**\n"
                "• `/start` - Open main menu\n"
                "• `/status` - Check userbot status & delay\n"
                "• `/delay <5-60>` - Set your delay (if enabled by owner)\n"
                "• `/logout` - Stop userbot & remove session\n"
                "• `/cancel` - Cancel ongoing action\n\n"
                f"👑 **Bot Owner:** {BOT_OWNER}"
            )
            await query.answer()

    @bot.on_message(
        filters.private & filters.text & ~filters.command(["start", "cancel", "status", "logout", "owner", "delay"]),
        group=1,
    )
    async def login_flow_handler(client: Client, message: Message) -> None:
        user_id = message.from_user.id
        if user_id in OWNER_STATES:
            return

        state = LOGIN_STATES.get(user_id)
        if not state:
            return

        step = state["step"]
        text = message.text.strip()

        if step == "awaiting_user_delay":
            await _apply_user_delay(user_id, text, message)
            return

        # --- Flow 1: Pyrogram Session String ---
        if step == "awaiting_session":
            status_msg = await message.reply_text("⏳ Verifying session string...")
            temp_client = Client(
                name=f"verify_{user_id}",
                api_id=API_ID,
                api_hash=API_HASH,
                session_string=text,
                in_memory=True,
            )
            try:
                await temp_client.start()
                me = await temp_client.get_me()
                await temp_client.stop()

                await save_user_session(
                    user_id=user_id,
                    tg_account_id=me.id,
                    first_name=me.first_name or "User",
                    username=me.username,
                    session_string=text,
                )
                started = await manager.start_userbot(user_id, text)
                await _cleanup_login_state(user_id)

                if started:
                    await status_msg.edit_text(
                        f"✅ **Logged in successfully!**\n"
                        f"Account: **{me.first_name}** (@{me.username or 'N/A'})\n\n"
                        "You can now use `/tagall <message>` in any group! (Only your account can trigger it.)"
                    )
                else:
                    await status_msg.edit_text("⚠️ Session saved, but userbot failed to start.")
            except Exception as e:
                logger.error(f"Session login error for {user_id}: {e}")
                try:
                    await temp_client.stop()
                except Exception:
                    pass
                await status_msg.edit_text(
                    "❌ Invalid or expired Pyrogram session string. Please try again or `/cancel`."
                )

        # --- Flow 2: Phone -> OTP -> 2FA ---
        elif step == "awaiting_phone":
            phone = text.replace(" ", "")
            status_msg = await message.reply_text("⏳ Sending OTP to your Telegram account...")
            temp_client = Client(
                name=f"otp_{user_id}",
                api_id=API_ID,
                api_hash=API_HASH,
                in_memory=True,
            )
            try:
                await temp_client.connect()
                sent_code = await temp_client.send_code(phone)
                state["client"] = temp_client
                state["phone"] = phone
                state["phone_code_hash"] = sent_code.phone_code_hash
                state["step"] = "awaiting_otp"
                await status_msg.edit_text(
                    "📩 **OTP Sent!**\n\n"
                    "Enter the OTP you received.\n"
                    "💡 *Tip:* Send it with spaces (e.g. `1 2 3 4 5`) so Telegram doesn't expire it!"
                )
            except PhoneNumberInvalid:
                await temp_client.disconnect()
                await status_msg.edit_text("❌ Invalid phone number. Include country code (e.g. `+919876543210`).")
            except ApiIdInvalid:
                await temp_client.disconnect()
                await _cleanup_login_state(user_id)
                await status_msg.edit_text("❌ Server API_ID/API_HASH configuration is invalid.")
            except Exception as e:
                logger.error(f"Send code error for {user_id}: {e}")
                await temp_client.disconnect()
                await status_msg.edit_text(f"❌ Failed to send OTP: `{e}`")

        elif step == "awaiting_otp":
            otp = text.replace(" ", "").replace("-", "")
            temp_client: Client = state["client"]
            phone: str = state["phone"]
            phone_code_hash: str = state["phone_code_hash"]

            status_msg = await message.reply_text("⏳ Verifying OTP...")
            try:
                await temp_client.sign_in(phone, phone_code_hash, otp)
                await _finalize_otp_login(user_id, temp_client, status_msg, manager)
            except SessionPasswordNeeded:
                state["step"] = "awaiting_2fa"
                await status_msg.edit_text(
                    "🔐 **2FA Password Required**\n\n"
                    "Your account has Two-Step Verification enabled. Please enter your 2FA password:"
                )
            except PhoneCodeInvalid:
                await status_msg.edit_text("❌ Invalid OTP. Please try again or `/cancel`.")
            except PhoneCodeExpired:
                await _cleanup_login_state(user_id)
                await status_msg.edit_text("❌ OTP expired. Please restart login with `/start`.")
            except BadRequest as e:
                await status_msg.edit_text(f"❌ Verification failed: `{e}`")

        elif step == "awaiting_2fa":
            password = text
            temp_client = state["client"]
            status_msg = await message.reply_text("⏳ Verifying 2FA password...")
            try:
                await temp_client.check_password(password)
                await _finalize_otp_login(user_id, temp_client, status_msg, manager)
            except PasswordHashInvalid:
                await status_msg.edit_text("❌ Incorrect 2FA password. Please try again or `/cancel`.")
            except Exception as e:
                await status_msg.edit_text(f"❌ 2FA verification failed: `{e}`")


async def _apply_user_delay(user_id: int, raw_value: str, message: Message) -> None:
    try:
        val = float(raw_value)
    except ValueError:
        await message.reply_text("❌ Invalid number. Enter a value between 5 and 60.")
        return

    if val < MIN_TAG_DELAY or val > MAX_TAG_DELAY:
        await message.reply_text(
            f"❌ Delay must be between **{int(MIN_TAG_DELAY)}** and **{int(MAX_TAG_DELAY)}** seconds."
        )
        return

    saved = await set_user_custom_delay(user_id, val)
    LOGIN_STATES.pop(user_id, None)
    delay_str = int(saved) if saved and saved.is_integer() else saved
    await message.reply_text(
        f"✅ Your account's tag delay is now set to **{delay_str} seconds**.",
        reply_markup=await _main_menu(user_id),
    )


async def _finalize_otp_login(
    user_id: int,
    temp_client: Client,
    status_msg: Message,
    manager: UserbotManager,
) -> None:
    session_string = await temp_client.export_session_string()
    me = await temp_client.get_me()
    await temp_client.disconnect()

    await save_user_session(
        user_id=user_id,
        tg_account_id=me.id,
        first_name=me.first_name or "User",
        username=me.username,
        session_string=session_string,
    )
    LOGIN_STATES.pop(user_id, None)

    started = await manager.start_userbot(user_id, session_string)
    if started:
        await status_msg.edit_text(
            f"✅ **Logged in successfully!**\n"
            f"Account: **{me.first_name}** (@{me.username or 'N/A'})\n\n"
            "You can now use `/tagall <message>` in any group! (Only your account can trigger it.)"
        )
    else:
        await status_msg.edit_text("⚠️ Logged in, but failed to start userbot.")


async def _send_status(user_id: int, message: Message, manager: UserbotManager) -> None:
    doc = await get_user_session(user_id)
    if not doc:
        await message.reply_text("❌ You are not logged in.", reply_markup=await _main_menu(user_id))
        return

    running = manager.is_running(user_id)
    state_label = "🟢 Running" if running else "🔴 Stopped"
    delay = await get_effective_delay(user_id)
    delay_str = int(delay) if float(delay).is_integer() else delay
    await message.reply_text(
        f"📊 **Account Status**\n\n"
        f"• Name: **{doc.get('first_name', 'User')}**\n"
        f"• Username: @{doc.get('username') or 'N/A'}\n"
        f"• Userbot: {state_label}\n"
        f"• Effective Tag Delay: `{delay_str}s`\n"
        f"• Group Command: `/tagall <message>`"
    )


async def _perform_logout(user_id: int, message: Message, manager: UserbotManager) -> None:
    await manager.stop_userbot(user_id)
    await delete_user_session(user_id)
    await _cleanup_login_state(user_id)
    await message.reply_text(
        "🚪 **Logged out!** Your session has been stopped and removed from the database.",
        reply_markup=await _main_menu(user_id),
    )
