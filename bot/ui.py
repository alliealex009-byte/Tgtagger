"""
Collapsible menus for the bot: the home dashboard and the command browser.

Telegram "rich messages" give real collapsible sections, tables and in-table
buttons (kurigram >= 2.2.28). Each page is also rendered as classic HTML with
expandable quotes, used when the library or Telegram rejects the rich version.

This module registers no handlers; bot/botcmds.py does.
"""
import asyncio
import html
import logging
import os
import tempfile

from pyrogram import types
from pyrogram.enums import ButtonStyle, ParseMode
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import BOT_OWNER, GROUP, HARDCODED_PREFIXES, WELCOME_IMAGE
from tools import categories, commands, parse_help_entry

logger = logging.getLogger("userbot.ui")

RICH_SUPPORTED = hasattr(types, "InputRichBlockDetails") and hasattr(types, "RichTextButton")

CAPABILITIES = [
    ("📣 TagAll Suite", "Mention all, admins or active members"),
    ("🎵 VC Player", "Hi-Fi audio & video in group calls"),
    ("📂 Media Saver", "Preserve disappearing & restricted media"),
    ("🤖 AI Agent", "Ask questions, search the web, read files"),
    ("🛡 Smart Shield", "DM anti-spam & auto-reactions"),
    ("🎮 Games & Stickers", "Word solvers, quote & meme stickers"),
]

VC_CONTROLS = [
    (".play / .vplay", "Stream audio / video"),
    (".pause / .resume", "Pause or continue"),
    (".skip / .end", "Next track / stop"),
    (".queue / .loop", "View queue / repeat"),
    (".vc1 / .vc0", "Start / end voice chat"),
]

SETUP_STEPS = [
    ("Authenticate", "Tap a Login button below or send /login"),
    ("Explore", "Open a category above or send /commands"),
    ("Customize", "Set preferences with /settings"),
    ("Benchmark", "Check latency with /ping"),
]


def _guarantees():
    return [
        ("Multi-User", "Each user connects their own account"),
        ("Privacy", "Only your logged-in account (and sudoers you add) can run its commands"),
        ("Owner", BOT_OWNER),
        ("Community", f"@{GROUP} (https://t.me/{GROUP})"),
    ]


def _esc(value) -> str:
    return html.escape(str(value), quote=False)


def _category_names():
    return [name for name, cmds in categories.items() if cmds]


def _help(cmd):
    desc, usage, example, note, warning, flags = parse_help_entry(
        commands.get(cmd, "Description not available")
    )

    def clean(text):
        return text.replace("[prefix]", ".").replace("`", "")

    return {
        "desc": clean(desc) or "Description not available",
        "usage": clean(usage) or f".{cmd}",
        "example": clean(example),
        "options": clean(flags),
        "note": clean(note),
        "warning": clean(warning),
    }


# ───────────────────────────── rich building blocks ─────────────────────────
def _bold(text):
    return types.RichTextBold(text=text)


def _code(text):
    return types.RichTextCode(text=text)


def _p(text):
    return types.InputRichBlockParagraph(text=text)


def _h(text, size=2):
    return types.InputRichBlockSectionHeading(text=text, size=size)


def _details(summary, blocks, is_open=False):
    return types.InputRichBlockDetails(summary=_bold(summary), blocks=blocks, is_open=is_open)


def _cell(text, header=False):
    return types.RichBlockTableCell(text=text, is_header=header or None)


def _table(rows, header=None):
    cells = [[_cell(c, header=True) for c in header]] if header else []
    cells += [[_cell(c) for c in row] for row in rows]
    return types.InputRichBlockTable(cells=cells, is_bordered=True)


def _pill(label, data):
    return types.RichTextButton(
        button=types.RichMessageButton(text=label, callback_data=data, style=ButtonStyle.PRIMARY)
    )


def _category_table():
    pills = [_pill(f"{i + 1}. {name}", f"ui:cat:{i}") for i, name in enumerate(_category_names())]
    rows = [pills[i:i + 2] for i in range(0, len(pills), 2)]
    if rows and len(rows[-1]) == 1:
        rows[-1].append("")
    return _table(rows)


# ───────────────────────────── pages ────────────────────────────────────────
class Page:
    def __init__(self, blocks, fallback, keyboard):
        self.blocks = blocks        # zero-argument callable: list of rich blocks
        self.fallback = fallback    # classic HTML version
        self.keyboard = keyboard


def _quote(title, lines):
    return f"<blockquote expandable><b>{title}</b>\n" + "\n".join(lines) + "</blockquote>"


def home_page(first_name, delay, keyboard):
    delay = int(delay) if float(delay).is_integer() else delay
    intro = "Ultimate Telegram Automation & TagAll Engine"
    tag_note = f"TagAll delay: {delay}s"

    def blocks():
        return [
            _h("🚀 USERBOT DEPLOYER", 1),
            _p([intro, " — Welcome, ", _bold(first_name), "!\n", tag_note]),
            _details("⚡ Key Capabilities & Engine",
                     [_table(CAPABILITIES, header=("Module", "Capability"))], is_open=True),
            _details("📌 Command Categories", [_category_table()]),
            _details("🎵 Voice Chat Controls",
                     [_table([(_code(c), d) for c, d in VC_CONTROLS], header=("Command", "Action"))]),
            _details("🚀 4-Step Quick Setup Guide",
                     [_p([_bold(f"{i}. {t}: "), d]) for i, (t, d) in enumerate(SETUP_STEPS, 1)]),
            _details("🛡 Support & Service Guarantees",
                     [_p([_bold(f"{t}: "), d]) for t, d in _guarantees()]),
            types.InputRichBlockFooter(text="Select an option below to get started:"),
        ]

    fallback = "\n".join([
        "🚀 <b>USERBOT DEPLOYER</b>",
        f"<i>{_esc(intro)}</i> — Welcome, <b>{_esc(first_name)}</b>!",
        tag_note,
        _quote("⚡ Key Capabilities &amp; Engine", [f"• <b>{_esc(t)}:</b> {_esc(d)}" for t, d in CAPABILITIES]),
        _quote("🎵 Voice Chat Controls", [f"• <code>{_esc(c)}</code> — {_esc(d)}" for c, d in VC_CONTROLS]),
        _quote("🚀 4-Step Quick Setup Guide", [f"{i}. <b>{_esc(t)}:</b> {_esc(d)}" for i, (t, d) in enumerate(SETUP_STEPS, 1)]),
        _quote("🛡 Support &amp; Service Guarantees", [f"• <b>{_esc(t)}:</b> {_esc(d)}" for t, d in _guarantees()]),
        "Select an option below to get started:",
    ])
    return Page(blocks, fallback, keyboard)


def _home_button():
    return [InlineKeyboardButton("🏠 Home Dashboard", callback_data="ui:home")]


def categories_page():
    names = _category_names()
    buttons = [
        InlineKeyboardButton(name, callback_data=f"ui:cat:{i}", style=ButtonStyle.PRIMARY)
        for i, name in enumerate(names)
    ]
    # The rich version has its buttons inside the table; the fallback needs them
    # on the keyboard.
    keyboard = InlineKeyboardMarkup([_home_button()])
    fallback_keyboard = InlineKeyboardMarkup(
        [buttons[i:i + 2] for i in range(0, len(buttons), 2)] + [_home_button()]
    )

    def blocks():
        return [
            _h("📌 Command Browser"),
            _details("📌 Command Categories", [_category_table()], is_open=True),
            types.InputRichBlockFooter(text="Tap a category to see its commands."),
        ]

    fallback = "📌 <b>Command Browser</b>\n\nSelect a category below:"
    page = Page(blocks, fallback, keyboard)
    page.fallback_keyboard = fallback_keyboard
    return page


def category_page(index):
    names = _category_names()
    if not 0 <= index < len(names):
        return categories_page()
    name, total = names[index], len(names)
    entries = [(cmd, _help(cmd)) for cmd in categories[name]]
    prefixes = "  ".join(HARDCODED_PREFIXES)

    buttons = [InlineKeyboardButton(cmd, callback_data=f"ui:cmd:{index}:{cmd}") for cmd, _ in entries]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    nav = []
    if index > 0:
        nav.append(InlineKeyboardButton("‹ Back", callback_data=f"ui:cat:{index - 1}", style=ButtonStyle.PRIMARY))
    nav.append(InlineKeyboardButton(f"📋 {index + 1}/{total}", callback_data="ui:cats"))
    if index < total - 1:
        nav.append(InlineKeyboardButton("Next ›", callback_data=f"ui:cat:{index + 1}", style=ButtonStyle.PRIMARY))
    rows += [nav, _home_button()]

    def blocks():
        return [
            _h(f"{name} COMMANDS"),
            _details(
                f"📂 Available Commands ({index + 1}/{total})",
                [_p(["• ", _code(f".{cmd}"), f" — {h['desc']}\n", _bold("Usage: "), _code(h["usage"])])
                 for cmd, h in entries],
                is_open=True,
            ),
            _details("📌 Available Prefixes", [_p(_code(prefixes))]),
            types.InputRichBlockFooter(text="Tap a command button below for full details."),
        ]

    lines = [f"• <code>.{_esc(cmd)}</code> — {_esc(h['desc'])}" for cmd, h in entries]
    fallback = "\n".join([
        f"<b>{_esc(name)} COMMANDS</b>",
        _quote(f"📂 Available Commands ({index + 1}/{total})", lines),
        f"<b>Prefixes:</b> <code>{_esc(prefixes)}</code>",
    ])
    return Page(blocks, fallback, InlineKeyboardMarkup(rows))


def command_page(index, cmd):
    if cmd not in commands:
        return category_page(index)
    h = _help(cmd)
    extras = [(label, h[key]) for label, key in
              (("Example", "example"), ("Options", "options"), ("Note", "note"), ("Warning", "warning"))
              if h[key]]
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("‹ Back to Category", callback_data=f"ui:cat:{index}", style=ButtonStyle.PRIMARY)],
        _home_button(),
    ])

    def blocks():
        out = [
            _h(f".{cmd}"),
            _p(h["desc"]),
            _details("📖 Usage", [_p(_code(h["usage"]))], is_open=True),
        ]
        out += [_details(label, [_p(value)]) for label, value in extras]
        out.append(_details("📌 Available Prefixes", [_p(_code("  ".join(HARDCODED_PREFIXES)))]))
        return out

    parts = [f"<b>.{_esc(cmd)}</b>", _esc(h["desc"]), f"<b>Usage:</b> <code>{_esc(h['usage'])}</code>"]
    if extras:
        parts.append(_quote("Details", [f"<b>{label}:</b> {_esc(value)}" for label, value in extras]))
    return Page(blocks, "\n".join(parts), keyboard)


# ───────────────────────────── welcome image ────────────────────────────────
# The bundled welcome.png is 8 MB; uploading it on every /start was the slow
# part. It is shrunk once, and after the first upload Telegram's file_id is
# reused so nothing is uploaded again.
_image = {"path": None, "file_id": None}


def _shrink(source):
    from PIL import Image

    target = os.path.join(tempfile.gettempdir(), f"welcome_small_{os.getpid()}.jpg")
    with Image.open(source) as img:
        img = img.convert("RGB")
        img.thumbnail((1280, 1280))
        img.save(target, "JPEG", quality=85, optimize=True)
    return target


async def prepare_welcome_image():
    source = WELCOME_IMAGE if WELCOME_IMAGE and os.path.exists(WELCOME_IMAGE) else "userbot.jpg"
    if not os.path.exists(source):
        return
    try:
        _image["path"] = await asyncio.to_thread(_shrink, source)
    except Exception as e:
        logger.warning("Could not shrink welcome image %s: %s", source, e)
        _image["path"] = source


def _remember_file_id(sent):
    rich = getattr(sent, "rich_message", None)
    for block in getattr(rich, "blocks", None) or []:
        file_id = getattr(getattr(block, "photo", None), "file_id", None)
        if file_id:
            _image["file_id"] = file_id
            return


def _photo_block(media):
    return types.InputRichBlockPhoto(photo=types.InputMediaPhoto(media=media))


# ───────────────────────────── delivery ─────────────────────────────────────
async def send_page(client, message, page, with_image=False):
    if RICH_SUPPORTED:
        media = None
        if with_image:
            if _image["path"] is None:
                await prepare_welcome_image()
            media = _image["file_id"] or _image["path"]
        # With the image first; if that is rejected, the menu without it.
        for attempt in ([media, None] if media else [None]):
            try:
                blocks = page.blocks()
                if attempt:
                    blocks.insert(0, _photo_block(attempt))
                sent = await client.send_rich_message(
                    chat_id=message.chat.id,
                    rich_message=types.InputRichMessage(blocks=blocks),
                    reply_markup=page.keyboard,
                )
                if attempt:
                    _remember_file_id(sent)
                return
            except FloodWait:
                raise
            except Exception as e:
                logger.warning("Rich message failed (image=%s): %s", bool(attempt), e)
                if attempt:
                    _image["file_id"] = None
    fb_kb = getattr(page, "fallback_keyboard", page.keyboard)
    if with_image:
        if _image["path"] is None:
            await prepare_welcome_image()
        photo = _image["file_id"] or _image["path"]
        if photo and len(page.fallback) <= 1024:
            try:
                sent = await message.reply_photo(
                    photo=photo,
                    caption=page.fallback,
                    parse_mode=ParseMode.HTML,
                    reply_markup=fb_kb,
                )
                if getattr(sent, "photo", None):
                    _image["file_id"] = sent.photo.file_id
                return
            except Exception as e:
                logger.warning("Fallback photo failed: %s", e)
    await message.reply(
        page.fallback,
        parse_mode=ParseMode.HTML,
        reply_markup=fb_kb,
        disable_web_page_preview=True,
    )


async def edit_page(query, page, with_image=False):
    try:
        if RICH_SUPPORTED:
            try:
                blocks = page.blocks()
                # Only a cached image: an edit should never wait on an upload.
                if with_image and _image["file_id"]:
                    blocks.insert(0, _photo_block(_image["file_id"]))
                await query.edit_message_text(
                    rich_message=types.InputRichMessage(blocks=blocks),
                    reply_markup=page.keyboard,
                )
                return
            except (FloodWait, MessageNotModified):
                raise
            except Exception as e:
                logger.warning("Rich edit failed: %s", e)
        fb_kb = getattr(page, "fallback_keyboard", page.keyboard)
        if getattr(query.message, "photo", None):
            try:
                await query.edit_message_caption(
                    caption=page.fallback[:1024],
                    parse_mode=ParseMode.HTML,
                    reply_markup=fb_kb,
                )
                return
            except Exception:
                await query.message.reply(
                    page.fallback,
                    parse_mode=ParseMode.HTML,
                    reply_markup=fb_kb,
                    disable_web_page_preview=True,
                )
                return
        await query.edit_message_text(
            page.fallback,
            parse_mode=ParseMode.HTML,
            reply_markup=fb_kb,
            disable_web_page_preview=True,
        )
    except MessageNotModified:
        pass
