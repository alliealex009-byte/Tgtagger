# Telegram TagAll Userbot Manager

A multi-user Telegram Control Bot + **Userbot** powered by **Pyrogram (Pyrofork)** and **MongoDB**. Multiple users can log into their own Telegram accounts independently—either via a **Pyrogram Session String** or **Phone Number + OTP + 2FA**—and run `/tagall <message>` in any group to tag every member one by one.

**Bot Owner:** [@Advik_prakashh](https://t.me/Advik_prakashh)

## Features

- **Multi-User Isolated Sessions**: Many users can use the bot at the same time, each with their own isolated session in MongoDB.
- **Owner-Only Tagging Control**: Only the user who added/logged into that account can trigger `/tagall` or `/stoptag` on it (`filters.me`).
- **Dual Login Methods**:
  - **Direct Login (Phone + OTP + 2FA)**: Interactive login inside the bot with automatic Two-Step Verification (`SessionPasswordNeeded`) support.
  - **Pyrogram Session String**: Instant login by pasting a Pyrogram v2 session string.
- **Delay Control (5–60 Seconds)**:
  - Configurable in `.env` (`TAG_DELAY=5.0`) and dynamically adjustable between **5 and 60 seconds** from the **Owner Panel**.
  - **Per-User Custom Delay Access**: The owner can enable custom delays for all users or grant/revoke custom delay access for specific User IDs (`/delay <5-60>`).
- **Owner Control Panel (`/owner`)**:
  - **Global Delay (5–60s)** control across all accounts.
  - **Grant / Revoke Custom Delay Access** (global toggle or per User ID).
  - **Broadcast** text, photos, videos, or documents to all bot users.
  - **Bot Stats** (users, active sessions, total runs, total mentions).
  - **Active Sessions Viewer**, **Disconnect User**, and **Stop All Active TagAlls**.
- **Welcome Banner & Menu**: `/start` sends a custom group-tagging welcome image (`assets/welcome.png`), multi-user instructions, and a direct button to **@Advik_prakashh**.
- **MongoDB Persistence**:
  - Stores user sessions, bot users, global settings, and tagall logs in MongoDB (`motor` async driver).
  - Optional at-rest Fernet encryption via `ENCRYPTION_KEY`.

## Project Structure

```text
telegram-tagall-userbot/
├── assets/
│   └── welcome.png        # Welcome banner image for /start
├── bot/
│   ├── __init__.py
│   ├── handlers.py        # /start, OTP+2FA & Session login, /status, /delay, /logout
│   └── owner.py           # /owner panel (delay control, broadcast, stats, sessions)
├── database/
│   ├── __init__.py
│   └── mongo.py           # Async MongoDB (motor) sessions, settings & logs
├── userbot/
│   ├── __init__.py
│   ├── manager.py         # Multi-user Pyrogram client lifecycle manager
│   └── tagall.py          # /tagall and /stoptag group handlers (5-60s delay)
├── utils/
│   ├── __init__.py
│   └── crypto.py          # Optional Fernet encryption for session strings
├── config.py              # Environment configuration loader
├── main.py                # Application entrypoint
├── requirements.txt
├── Dockerfile
├── .env.example
└── .gitignore
```

## Setup & Deployment

### 1. Clone & Configure

```bash
git clone https://github.com/<your-username>/telegram-tagall-userbot.git
cd telegram-tagall-userbot
cp .env.example .env
```

Edit `.env` with your credentials:
- `API_ID` & `API_HASH`: Obtain from [my.telegram.org](https://my.telegram.org).
- `BOT_TOKEN`: Obtain from [@BotFather](https://t.me/BotFather).
- `OWNER_IDS`: Comma-separated Telegram User IDs for `/owner` panel access (get yours from `@userinfobot`).
- `MONGO_URI`: Your MongoDB Atlas or local MongoDB connection string.
- `TAG_DELAY`: Initial global delay in seconds (`5.0` to `60.0`, defaults to `5.0`).
- `BOT_OWNER`: Owner handle shown in `/start` and `/help` (defaults to `@Advik_prakashh`).
- `ENCRYPTION_KEY` *(optional)*: Generate with:
  ```bash
  python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

### 2. Run Locally / on VPS

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

### 3. Run with Docker

```bash
docker build -t tagall-userbot .
docker run -d --name tagall-userbot --env-file .env --restart unless-stopped tagall-userbot
```
