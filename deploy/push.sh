#!/bin/sh
# From a laptop checkout: sync code to the VPS and reinstall. Never touches venv/ or data/ there.
set -eu
cd "$(dirname "$0")/.."
# The server once ran this laptop's copy, ten pull requests behind main. Deploy main as it is on GitHub, or say so.
if [ "${WXBOT_PUSH_ANY:-}" != 1 ]; then
  git fetch -q origin main
  if [ -n "$(git status --porcelain)" ] || [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
    echo "This checkout is not origin/main without local changes. Run git pull first, or WXBOT_PUSH_ANY=1 $0" >&2
    exit 1
  fi
fi
rsync -a --delete --exclude /venv --exclude /data --exclude /.env --exclude .venv --exclude .scratch \
  --exclude .git --exclude __pycache__ --exclude .pytest_cache ./ mcs21-vps:/opt/wechat-bot/
ssh mcs21-vps 'sh /opt/wechat-bot/deploy/install.sh && systemctl restart wechat-bot && systemctl is-active wechat-bot'
