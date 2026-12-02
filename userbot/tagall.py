import asyncio
import html
import logging
from typing import Dict, Tuple

from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import ChatWriteForbidden, FloodWait, SlowmodeWait
from pyrogram.types import Message

from database.mongo import get_effective_delay, log_tagall_run

logger = logging.getLogger(__name__)

# Tracks active tagall tasks per (owner_user_id, chat_id)
ACTIVE_TAGALL_TASKS: Dict[Tuple[int, int], asyncio.Event] = {}


def register_tagall_handlers(app: Client, owner_user_id: int) -> None:
    # filters.me ensures ONLY the user who owns/added this account can trigger tagging
    @app.on_message(filters.me & filters.group & filters.command(["tagall"], prefixes=["/", "."]))
    async def tagall_handler(client: Client, message: Message) -> None:
        chat_id = message.chat.id
        task_key = (owner_user_id, chat_id)

        if task_key in ACTIVE_TAGALL_TASKS:
            await message.reply_text("⚠️ A tagall task is already running in this group. Use `/stoptag` to stop it.")
            return

        parts = message.text.split(maxsplit=1) if message.text else []
        custom_text = parts[1].strip() if len(parts) > 1 else ""
        if not custom_text and message.reply_to_message and message.reply_to_message.text:
            custom_text = message.reply_to_message.text.strip()

        if not custom_text:
            custom_text = "👋 Attention everyone!"

        escaped_text = html.escape(custom_text)
        stop_event = asyncio.Event()
        ACTIVE_TAGALL_TASKS[task_key] = stop_event

        delay_seconds = await get_effective_delay(owner_user_id)

        try:
            await message.delete()
        except Exception:
            pass

        tagged_count = 0
        stopped_early = False

        try:
            async for member in client.get_chat_members(chat_id):
                if stop_event.is_set():
                    stopped_early = True
                    break

                user = member.user
                if not user or user.is_bot or user.is_deleted or user.is_self:
                    continue

                display_name = html.escape(user.first_name or "User")
                mention_html = f'<a href="tg://user?id={user.id}">{display_name}</a>'
                msg_text = f"{mention_html} {escaped_text}"

                while not stop_event.is_set():
                    try:
                        await client.send_message(
                            chat_id=chat_id,
                            text=msg_text,
                            parse_mode=ParseMode.HTML,
                            disable_web_page_preview=True,
                        )
                        tagged_count += 1
                        break
                    except FloodWait as e:
                        wait_time = int(e.value) + 1
                        logger.warning(f"FloodWait {wait_time}s for user {owner_user_id} in chat {chat_id}")
                        await asyncio.sleep(wait_time)
                    except SlowmodeWait as e:
                        await asyncio.sleep(int(e.value) + 1)
                    except ChatWriteForbidden:
                        logger.warning(f"Cannot write in chat {chat_id}")
                        stop_event.set()
                        stopped_early = True
                        break
                    except Exception as e:
                        logger.error(f"Error tagging user {user.id} in chat {chat_id}: {e}")
                        break

                if not stop_event.is_set():
                    await asyncio.sleep(delay_seconds)

        finally:
            ACTIVE_TAGALL_TASKS.pop(task_key, None)
            chat_title = message.chat.title or str(chat_id)
            try:
                await log_tagall_run(
                    user_id=owner_user_id,
                    chat_id=chat_id,
                    chat_title=chat_title,
                    tagged_count=tagged_count,
                    stopped_early=stopped_early,
                )
            except Exception as e:
                logger.error(f"Failed to log tagall run: {e}")

            status_msg = (
                f"🛑 Tagall stopped. Tagged <b>{tagged_count}</b> members."
                if stopped_early
                else f"✅ Tagall completed! Tagged <b>{tagged_count}</b> members."
            )
            try:
                await client.send_message(chat_id, status_msg, parse_mode=ParseMode.HTML)
            except Exception:
                pass

    @app.on_message(filters.me & filters.group & filters.command(["stoptag", "cancel"], prefixes=["/", "."]))
    async def stoptag_handler(client: Client, message: Message) -> None:
        task_key = (owner_user_id, message.chat.id)
        stop_event = ACTIVE_TAGALL_TASKS.get(task_key)
        if stop_event:
            stop_event.set()
            await message.reply_text("🛑 Stopping tagall...")
        else:
            await message.reply_text("ℹ️ No active tagall task in this group.")
