import asyncio
import html
import logging
import time

from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ParseMode
from pyrogram.errors import (
    ApiIdInvalid,
    BadRequest,
    PasswordHashInvalid,
    PhoneCodeExpired,
    PhoneCodeInvalid,
    FloodWait,
    PhoneNumberInvalid,
    SessionPasswordNeeded,
)
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import API_HASH, API_ID, BOT_OWNER, MAX_TAG_DELAY, MIN_TAG_DELAY
from utils.multi_user import (
    LOGIN_STATES,
    OWNER_STATES,
    can_user_set_delay,
    delete_user_account,
    get_effective_delay,
    save_user_account,
    set_user_custom_delay,
    start_userbot_session,
    stop_userbot_session,
)

logger = logging.getLogger("userbot.deployer")

LOGIN_TTL = 600  # seconds a pending OTP/2FA login stays valid
_LOCKS: dict = {}


def _lock(user_id: int) -> asyncio.Lock:
    return _LOCKS.setdefault(user_id, asyncio.Lock())


async def _ensure_connected(temp_client: Client) -> None:
    """Re-open the MTProto connection of a pending-login client if it dropped.

    The temp client is created with connect() (not start()), so nothing keeps it
    alive while the user is typing the OTP / 2FA password. If the link drops in
    that window every call fails with "Client has not been started yet". The
    auth key lives in the client's in-memory storage, so simply connecting again
    resumes the same login attempt.
    """
    if temp_client.is_connected:
        return
    try:
        await temp_client.connect()
    except ConnectionError:
        # already connected by a concurrent task
        if not temp_client.is_connected:
            raise


async def _safe_disconnect(temp_client) -> None:
    try:
        if temp_client is not None and temp_client.is_connected:
            await temp_client.disconnect()
    except Exception:
        pass



async def _cleanup_login_state(user_id: int) -> None:
    state = LOGIN_STATES.pop(user_id, None)
    if state and state.get("client"):
        await _safe_disconnect(state["client"])


@Client.on_message(filters.private & filters.command("login"))
async def login_cmd(client: Client, message: Message) -> None:
    await message.reply_text(
        "🔐 <b>Choose a Login Method</b>\n"
        "<blockquote>Connect your Telegram account via Phone (OTP + 2FA) or Session String.</blockquote>",
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("📱 Phone Number (OTP + 2FA)", callback_data="login_otp", style=ButtonStyle.SUCCESS)],
                [InlineKeyboardButton("🔑 Pyrogram Session String", callback_data="login_session", style=ButtonStyle.PRIMARY)],
            ]
        ),
        parse_mode=ParseMode.HTML,
    )


@Client.on_message(filters.private & filters.command("logout"))
async def logout_cmd(client: Client, message: Message) -> None:
    user_id = message.from_user.id
    await stop_userbot_session(user_id)
    delete_user_account(user_id)
    await _cleanup_login_state(user_id)
    await message.reply_text("🚪 <b>Logged out!</b> Your userbot has been stopped and removed.", parse_mode=ParseMode.HTML)


@Client.on_message(filters.private & filters.command("cancel"))
async def cancel_cmd(client: Client, message: Message) -> None:
    user_id = message.from_user.id
    had = user_id in LOGIN_STATES or user_id in OWNER_STATES
    await _cleanup_login_state(user_id)
    OWNER_STATES.pop(user_id, None)
    if had:
        await message.reply_text("❌ Action cancelled.")
    else:
        await message.reply_text("ℹ️ Nothing active to cancel.")


@Client.on_message(filters.private & filters.command("delay"))
async def delay_cmd(client: Client, message: Message) -> None:
    user_id = message.from_user.id
    if not can_user_set_delay(user_id):
        await message.reply_text(
            f"🔒 Custom delay is managed by the bot owner ({html.escape(BOT_OWNER)}).\n"
            f"Current delay for your account: <code>{get_effective_delay(user_id)}s</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        LOGIN_STATES[user_id] = {"step": "awaiting_user_delay"}
        await message.reply_text(
            f"⏱️ Send your desired TagAll delay between <b>{int(MIN_TAG_DELAY)}</b> and <b>{int(MAX_TAG_DELAY)}</b> seconds.",
            parse_mode=ParseMode.HTML,
        )
        return

    await _apply_user_delay(user_id, parts[1].strip(), message)


@Client.on_callback_query(filters.regex(r"^(login_otp|login_session|user_set_delay|logout_user)$"))
async def deployer_callbacks(client: Client, query: CallbackQuery) -> None:
    user_id = query.from_user.id
    data = query.data

    if data == "login_session":
        await _cleanup_login_state(user_id)
        LOGIN_STATES[user_id] = {"step": "awaiting_session"}
        await query.message.reply_text(
            "🔑 <b>Pyrogram / Kurigram Session Login</b>\n\n"
            "Please send your <b>Session String</b>.\n"
            "Send <code>/cancel</code> anytime to abort.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "login_otp":
        await _cleanup_login_state(user_id)
        LOGIN_STATES[user_id] = {"step": "awaiting_phone"}
        await query.message.reply_text(
            "📱 <b>Direct Login via OTP &amp; 2FA</b>\n\n"
            "Please send your phone number in international format "
            "(e.g. <code>+919876543210</code>).\n"
            "Send <code>/cancel</code> anytime to abort.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "user_set_delay":
        if not can_user_set_delay(user_id):
            await query.answer("🔒 Custom delay access is not enabled for your account.", show_alert=True)
            return
        await _cleanup_login_state(user_id)
        LOGIN_STATES[user_id] = {"step": "awaiting_user_delay"}
        await query.message.reply_text(
            f"⏱️ <b>Set Your Account Tag Delay</b>\n\n"
            f"Send a number between <b>{int(MIN_TAG_DELAY)}</b> and <b>{int(MAX_TAG_DELAY)}</b> seconds.\n"
            "Send <code>/cancel</code> to abort.",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()

    elif data == "logout_user":
        await stop_userbot_session(user_id)
        delete_user_account(user_id)
        await _cleanup_login_state(user_id)
        await query.message.reply_text("🚪 <b>Logged out!</b> Session removed.", parse_mode=ParseMode.HTML)
        await query.answer()


@Client.on_message(
    filters.private
    & filters.text
    & ~filters.command(["start", "login", "logout", "cancel", "delay", "owner", "commands", "settings", "status", "ping"]),
    group=2,
)
async def deployer_text_handler(client: Client, message: Message) -> None:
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

    if step == "awaiting_session":
        status_msg = await message.reply_text("⏳ Verifying session string...")
        temp_client = Client(
            f"verify_{user_id}",
            api_id=API_ID,
            api_hash=API_HASH,
            session_string=text,
            in_memory=True,
        )
        try:
            await temp_client.start()
            me = temp_client.me
            await temp_client.stop()

            save_user_account(
                user_id=user_id,
                tg_account_id=me.id,
                first_name=me.first_name or "User",
                username=me.username,
                session_string=text,
            )
            started = await start_userbot_session(user_id, text)
            await _cleanup_login_state(user_id)

            if started:
                await status_msg.edit_text(
                    f"✅ <b>Logged in successfully!</b>\n"
                    f"Account: <b>{html.escape(me.first_name or 'User')}</b> (@{html.escape(me.username or 'N/A')})\n\n"
                    "All userbot commands (including <code>.tagall</code> / <code>!tagall</code>) are now active!",
                    parse_mode=ParseMode.HTML,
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
                "❌ Invalid or expired session string. Please try again or <code>/cancel</code>.",
                parse_mode=ParseMode.HTML,
            )

    elif step == "awaiting_phone":
        phone = text.replace(" ", "")
        status_msg = await message.reply_text("⏳ Sending OTP to your Telegram account...")
        temp_client = Client(
            f"otp_{user_id}",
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
            state["ts"] = time.time()
            await status_msg.edit_text(
                "📩 <b>OTP Sent!</b>\n\n"
                "Enter the OTP you received.\n"
                "💡 <i>Tip:</i> Send it with spaces (e.g. <code>1 2 3 4 5</code>) so Telegram doesn't expire it!",
                parse_mode=ParseMode.HTML,
            )
        except PhoneNumberInvalid:
            await _safe_disconnect(temp_client)
            await status_msg.edit_text(
                "❌ Invalid phone number. Include country code (e.g. <code>+919876543210</code>).",
                parse_mode=ParseMode.HTML,
            )
        except ApiIdInvalid:
            await _safe_disconnect(temp_client)
            await _cleanup_login_state(user_id)
            await status_msg.edit_text("❌ Server API_ID/API_HASH configuration is invalid.")
        except FloodWait as e:
            await _safe_disconnect(temp_client)
            await _cleanup_login_state(user_id)
            await status_msg.edit_text(f"⏳ Too many attempts. Try again in <b>{e.value}s</b>.", parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.error(f"Send code error for {user_id}: {e}")
            await _safe_disconnect(temp_client)
            await status_msg.edit_text(f"❌ Failed to send OTP: <code>{html.escape(str(e))}</code>", parse_mode=ParseMode.HTML)

    elif step in ("awaiting_otp", "awaiting_2fa"):
        async with _lock(user_id):
            await _handle_code_or_password(user_id, state, step, text, message)


async def _handle_code_or_password(user_id: int, state: dict, step: str, text: str, message: Message) -> None:
    temp_client: Client = state["client"]

    if time.time() - state.get("ts", 0) > LOGIN_TTL:
        await _cleanup_login_state(user_id)
        await message.reply_text("⌛ Login session expired. Send /login to start again.")
        return

    status_msg = await message.reply_text("⏳ Verifying OTP..." if step == "awaiting_otp" else "⏳ Verifying 2FA password...")
    try:
        await _ensure_connected(temp_client)

        if step == "awaiting_otp":
            otp = text.replace(" ", "").replace("-", "")
            try:
                signed = await temp_client.sign_in(state["phone"], state["phone_code_hash"], otp)
            except SessionPasswordNeeded:
                state["step"] = "awaiting_2fa"
                state["ts"] = time.time()
                await status_msg.edit_text(
                    "🔐 <b>2FA Password Required</b>\n\n"
                    "Your account has Two-Step Verification enabled. Please enter your 2FA password:",
                    parse_mode=ParseMode.HTML,
                )
                return
        else:
            signed = await temp_client.check_password(text)

        await _finalize_otp_login(user_id, temp_client, signed, status_msg)

    except PhoneCodeInvalid:
        await status_msg.edit_text("❌ Invalid OTP. Please try again or <code>/cancel</code>.", parse_mode=ParseMode.HTML)
    except PhoneCodeExpired:
        await _cleanup_login_state(user_id)
        await status_msg.edit_text("❌ OTP expired. Please restart login with <code>/login</code>.", parse_mode=ParseMode.HTML)
    except PasswordHashInvalid:
        await status_msg.edit_text("❌ Incorrect 2FA password. Please try again or <code>/cancel</code>.", parse_mode=ParseMode.HTML)
    except FloodWait as e:
        await status_msg.edit_text(f"⏳ Too many attempts. Wait <b>{e.value}s</b> and try again.", parse_mode=ParseMode.HTML)
    except ConnectionError:
        await _cleanup_login_state(user_id)
        await status_msg.edit_text(
            "⚠️ Connection to Telegram was lost during login.\n"
            "Please send /login and start again.",
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        logger.exception(f"Login verification failed for {user_id}")
        await status_msg.edit_text(
            f"❌ Verification failed: <code>{html.escape(str(e))}</code>\nTry again or send /cancel.",
            parse_mode=ParseMode.HTML,
        )


async def _finalize_otp_login(user_id: int, temp_client: Client, signed, status_msg: Message) -> None:
    # sign_in() returns User on success, or TermsOfService / False in odd cases.
    me = signed if getattr(signed, "id", None) else None
    session_string = await temp_client.export_session_string()
    if me is None:
        me = await temp_client.get_me()
    await _safe_disconnect(temp_client)

    save_user_account(
        user_id=user_id,
        tg_account_id=me.id,
        first_name=me.first_name or "User",
        username=me.username,
        session_string=session_string,
    )
    LOGIN_STATES.pop(user_id, None)

    started = await start_userbot_session(user_id, session_string)
    if started:
        await status_msg.edit_text(
            f"✅ <b>Logged in successfully!</b>\n"
            f"Account: <b>{html.escape(me.first_name or 'User')}</b> (@{html.escape(me.username or 'N/A')})\n\n"
            "All userbot commands (including <code>.tagall</code> / <code>!tagall</code>) are now active!",
            parse_mode=ParseMode.HTML,
        )
    else:
        await status_msg.edit_text("⚠️ Logged in, but failed to start userbot. Check server logs.")


async def _apply_user_delay(user_id: int, raw_value: str, message: Message) -> None:
    try:
        val = float(raw_value)
    except ValueError:
        await message.reply_text("❌ Invalid number. Enter a value between 5 and 60.")
        return

    if val < MIN_TAG_DELAY or val > MAX_TAG_DELAY:
        await message.reply_text(
            f"❌ Delay must be between <b>{int(MIN_TAG_DELAY)}</b> and <b>{int(MAX_TAG_DELAY)}</b> seconds.",
            parse_mode=ParseMode.HTML,
        )
        return

    saved = set_user_custom_delay(user_id, val)
    LOGIN_STATES.pop(user_id, None)
    delay_str = int(saved) if saved and saved.is_integer() else saved
    await message.reply_text(
        f"✅ Your account's TagAll delay is now set to <b>{delay_str} seconds</b>.",
        parse_mode=ParseMode.HTML,
    )
