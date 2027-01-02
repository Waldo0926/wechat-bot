#!/usr/bin/env bash
#
# Check that the newest wechat-bot SQLite backup is valid and under MAX_AGE_HOURS
# (default: 36 hours). Does not modify live data/kb.sqlite or existing backups.
#
#   deploy/check-backup-freshness.sh
#   BACKUP_DIR=/tmp/test-backups MAX_AGE_HOURS=36 deploy/check-backup-freshness.sh
set -euo pipefail

WXBOT_HOME="${WXBOT_HOME:-/opt/wechat-bot}"
PYTHON="${PYTHON:-$WXBOT_HOME/venv/bin/python}"
BACKUP_DIR="${BACKUP_DIR:-$WXBOT_HOME/data/backups}"
MAX_AGE_HOURS="${MAX_AGE_HOURS:-36}"

cd "$WXBOT_HOME"
exec "$PYTHON" -m wxbot backup-check --dir "$BACKUP_DIR" --max-age-hours "$MAX_AGE_HOURS" "$@"
