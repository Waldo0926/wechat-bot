#!/usr/bin/env bash
#
# Restore-drill the newest wechat-bot SQLite backup into a disposable temporary
# directory, verify SQLite integrity, table count, and key row counts, then
# delete the temporary copy. Never touches live data/kb.sqlite or backups.
#
#   deploy/backup-drill.sh
#   NO_NOTIFY=1 deploy/backup-drill.sh /opt/wechat-bot/data/backups/kb-20270102-033000.sqlite
set -euo pipefail

WXBOT_HOME="${WXBOT_HOME:-/opt/wechat-bot}"
PYTHON="${PYTHON:-$WXBOT_HOME/venv/bin/python}"
BACKUP_DIR="${BACKUP_DIR:-$WXBOT_HOME/data/backups}"
NO_NOTIFY="${NO_NOTIFY:-0}"

notify_args=()
if [[ "$NO_NOTIFY" != "1" ]]; then
  notify_args+=(--notify)
fi

cd "$WXBOT_HOME"
if [[ $# -ge 1 && -f "$1" ]]; then
  file="$1"
  shift
  exec "$PYTHON" -m wxbot backup-drill --file "$file" "${notify_args[@]}" "$@"
fi
exec "$PYTHON" -m wxbot backup-drill --dir "$BACKUP_DIR" "${notify_args[@]}" "$@"
