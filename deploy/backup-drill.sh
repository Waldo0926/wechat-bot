#!/usr/bin/env bash
#
# Restore-drill the newest wechat-bot SQLite backup into a disposable temporary
# directory, verify SQLite integrity, table count, and key row counts, then
# delete the temporary copy. Never touches live data/kb.sqlite or backups.
#
#   deploy/backup-drill.sh
#   deploy/backup-drill.sh /opt/wechat-bot/data/backups/kb-20270102-033000.sqlite
set -euo pipefail

WXBOT_HOME="${WXBOT_HOME:-/opt/wechat-bot}"
PYTHON="${PYTHON:-$WXBOT_HOME/venv/bin/python}"
BACKUP_DIR="${BACKUP_DIR:-$WXBOT_HOME/data/backups}"

cd "$WXBOT_HOME"
if [[ $# -ge 1 && -f "$1" ]]; then
  file="$1"
  shift
  exec "$PYTHON" -m wxbot backup-drill --file "$file" "$@"
fi
exec "$PYTHON" -m wxbot backup-drill --dir "$BACKUP_DIR" "$@"
