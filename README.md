# Telegram TagAll Userbot Manager

A Telegram Control Bot + multi-user **Userbot** powered by **Pyrogram (Pyrofork)** and **MongoDB**. Users can log into their Telegram account directly through the bot—either via a **Pyrogram Session String** or **Phone Number + OTP + 2FA**—and run `/tagall <message>` in any group to tag every member one by one.

## Features

- **Dual Login Methods**:
  - **Direct Login (Phone + OTP + 2FA)**: Interactive login inside the bot with automatic Two-Step Verification (`SessionPasswordNeeded`) support.
  - **Pyrogram Session String**: Instant login by pasting a Pyrogram v2 session string.
- **One-by-One Group Tagging**:
  - `/tagall <message>` (or `.tagall <message>`, or replying to a message with `/tagall`) tags all non-bot, non-deleted group members individually.
  - Built-in `FloodWait` and `SlowmodeWait` handling with configurable delay (`TAG_DELAY`).
  - `/stoptag` (or `/cancel`) to stop an ongoing tagall run at any time.
- **MongoDB Persistence**:
  - Stores user sessions in MongoDB (`motor` async driver) and automatically restores all active userbots on restart.
  - Optional at-rest Fernet encryption via `ENCRYPTION_KEY`.
  - Logs tagall runs in the `tag_logs` collection.

## Project Structure

```text
telegram-tagall-userbot/
├── bot/
│   ├── __init__.py
│   └── handlers.py        # /start, OTP+2FA & Session login flows, /status, /logout
├── database/
│   ├── __init__.py
│   └── mongo.py           # Async MongoDB (motor) session & log operations
├── userbot/
│   ├── __init__.py
│   ├── manager.py         # Multi-user Pyrogram client lifecycle manager
│   └── tagall.py          # /tagall and /stoptag group handlers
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
- `MONGO_URI`: Your MongoDB Atlas or local MongoDB connection string.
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

## Usage

1. Open your bot on Telegram and send `/start`.
2. Choose **Login via Phone (OTP + 2FA)** or **Login via Pyrogram Session**.
   - *Tip for OTP*: Send the OTP with spaces (e.g. `1 2 3 4 5`) so Telegram doesn't invalidate the code when sent inside a Telegram chat.
3. Once connected, go to any Telegram group and send:
   ```text
   /tagall Meeting starts in 5 minutes!
   ```
4. To stop tagging early, send `/stoptag` in the same group.
