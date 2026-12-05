import asyncio
import logging

from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import Message

from tools import (
    HARDCODED_PREFIXES,
    edit_or_reply,
    get_args_from_caret,
    is_admin,
    styled_error,
    sudoers_filter,
)
from utils.entities_helper import (
    clear_loop,
    extract_payload_with_entities,
    register_loop,
)
from utils.message import Msg

logger = logging.getLogger("userbot")
_MAX_FLOOD_WAIT = 60


def _is_owner(message: Message) -> bool:
    return bool(message.from_user and message.from_user.is_self)


async def _dm_blast(client, message, *, verb, emoji, needs_text, make_provider, done_msg, sent_emoji):
    try:
        if not _is_owner(message):
            await edit_or_reply(
                message,
                styled_error(
                    f"DM {verb} is owner-only",
                    hint="It sends unsolicited DMs from the account owner's identity.",
                ),
            )
            return

        args = get_args_from_caret(message)

        if message.reply_to_message and message.reply_to_message.from_user:
            target_user = message.reply_to_message.from_user
            if needs_text:
                if not args or len(args) < 2:
                    await edit_or_reply(message, f"Usage: reply + [prefix]dm{verb} <count> <msg>")
                    return
            else:
                if not args:
                    await edit_or_reply(message, f"Usage: reply + [prefix]dm{verb} <count>")
                    return
            try:
                count = int(args[0])
            except ValueError:
                await edit_or_reply(message, Msg.ERR_INVALID_COUNT_NUMBER)
                return
        else:
            await edit_or_reply(message, Msg.ERR_REPLY_USER_MSG)
            return

        if count < 1 or count > 100:
            await edit_or_reply(message, Msg.ERR_COUNT_1_100)
            return

        # Preserve Telegram Premium custom emojis & formatting entities
        payload_text, payload_entities = extract_payload_with_entities(message, skip_tokens=2)
        if not payload_text:
            payload_text = make_provider(args)()
            payload_entities = None

        if needs_text and (not payload_text or not payload_text.strip()):
            await edit_or_reply(message, "Provide a message to spam")
            return

        if is_admin(target_user.id):
            return await edit_or_reply(message, f"Cannot DM {verb} the owner")

        stop_event = register_loop(client.me.id, message.chat.id, "dmspam")
        status = await edit_or_reply(
            message, f"{emoji} DM {verb}ing {target_user.mention}... (use `.stop` to cancel)"
        )

        success_count = 0
        failed_count = 0
        stopped_early = False

        send_kwargs = {"disable_web_page_preview": True}
        if payload_entities:
            send_kwargs["entities"] = payload_entities
            send_kwargs["parse_mode"] = ParseMode.DISABLED

        try:
            for _ in range(count):
                if stop_event.is_set():
                    stopped_early = True
                    break
                try:
                    await client.send_message(target_user.id, payload_text, **send_kwargs)
                    success_count += 1
                    await asyncio.sleep(0.2)
                except FloodWait as e:
                    if e.value > _MAX_FLOOD_WAIT:
                        await status.edit(
                            f"⏳ <b>Stopped: Telegram asked for a {e.value}s wait.</b>\n"
                            f"✅ Sent: {success_count}/{count}"
                        )
                        return
                    await asyncio.sleep(e.value)
                    if stop_event.is_set():
                        stopped_early = True
                        break
                    try:
                        await client.send_message(target_user.id, payload_text, **send_kwargs)
                        success_count += 1
                    except Exception:
                        failed_count += 1
                except Exception as e:
                    failed_count += 1
                    if "blocked" in str(e).lower() or "user_is_blocked" in str(e).lower():
                        await status.edit(f"❌ <b>User has blocked the bot!</b>\n✅ Sent: {success_count}/{count}")
                        return
        finally:
            clear_loop(client.me.id, message.chat.id, "dmspam", stop_event)

        title = f"🛑 DM {verb.capitalize()} Stopped" if stopped_early else f"{emoji} DM {verb.capitalize()} Completed"
        result_text = (
            f"<b>{title}</b>\n\n"
            f"<blockquote>\n"
            f"<b>• Delivered:</b> {success_count} / {count}\n"
            f"<b>• Failed:</b> {failed_count}\n"
            f"</blockquote>"
        )
        await status.edit(result_text)

    except Exception as e:
        await edit_or_reply(message, styled_error(f"DM {verb} failed: {e}"))


@Client.on_message(filters.command("dmspam", prefixes=HARDCODED_PREFIXES) & (filters.me | sudoers_filter()) & filters.group)
async def dmspam(client: Client, message: Message):
    """Spam a user in their DM - works only in groups when replying to a user"""
    await _dm_blast(
        client,
        message,
        verb="spam",
        emoji="📨",
        needs_text=True,
        make_provider=lambda args: (lambda: " ".join(args[1:])),
        done_msg=Msg.OK_DM_SPAM_DONE,
        sent_emoji="📨",
    )
