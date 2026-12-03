#!/usr/bin/env bash
# Nub Userbot — one-command VPS updater.
# Pulls the latest code from GitHub, refreshes dependencies and restarts the bot.
# Usage:  bash update.sh            (auto-detects docker / systemd / pm2 / screen)
#         BRANCH=dev bash update.sh
# Your .env, downloads/ and state/ (sessions, DB) are never touched.
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
BRANCH="${BRANCH:-$(git rev-parse --abbrev-ref HEAD)}"
SERVICE="${SERVICE:-nub-userbot}"

echo "▶ Fetching latest code ($BRANCH)…"
git fetch --all --prune
OLD=$(git rev-parse HEAD)
# Keep local .env; discard accidental local edits to tracked files so pull never conflicts.
git stash push --include-untracked -m "autoupdate-$(date +%s)" -- . ':!.env' >/dev/null 2>&1 || true
git reset --hard "origin/$BRANCH"
NEW=$(git rev-parse HEAD)

if [ "$OLD" = "$NEW" ]; then echo "✔ Already up to date ($NEW)."; else
  echo "✔ Updated $OLD → $NEW"; git --no-pager log --oneline "$OLD..$NEW" | head -15; fi

restart_done=0
if [ -f docker-compose.yml ] && command -v docker >/dev/null 2>&1 && docker compose ps >/dev/null 2>&1; then
  echo "▶ Rebuilding & restarting Docker container…"
  docker compose up -d --build
  docker image prune -f >/dev/null 2>&1 || true
  restart_done=1
else
  if [ -d venv ]; then source venv/bin/activate; elif [ -d .venv ]; then source .venv/bin/activate; fi
  echo "▶ Installing dependencies…"
  pip install -q --upgrade pip
  pip install -q -r requirements.txt
  if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q "^$SERVICE.service"; then
    echo "▶ Restarting systemd service $SERVICE…"; sudo systemctl restart "$SERVICE"; restart_done=1
  elif command -v pm2 >/dev/null 2>&1 && pm2 describe "$SERVICE" >/dev/null 2>&1; then
    echo "▶ Restarting pm2 process $SERVICE…"; pm2 restart "$SERVICE"; restart_done=1
  elif command -v screen >/dev/null 2>&1 && screen -ls | grep -q "$SERVICE"; then
    echo "▶ Restarting screen session $SERVICE…"
    screen -S "$SERVICE" -X quit || true
    screen -dmS "$SERVICE" bash -c "cd '$PWD' && python3 main.py"; restart_done=1
  fi
fi

[ "$restart_done" = 1 ] && echo "✅ Done — bot restarted." || echo "⚠ Code updated, but no service found. Restart manually (python3 main.py) or set SERVICE=<name>."
