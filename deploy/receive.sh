#!/bin/sh
# The forced command of the GitHub Actions deploy key (root's authorized_keys on the VPS):
#   command="/usr/local/sbin/wechat-bot-receive",restrict ssh-ed25519 AAAA... wechat-bot-actions
# The workflow sends the tested commit's files as a tar.gz on stdin and its SHA as the command. This puts them in
# /opt/wechat-bot the way deploy/push.sh does (venv/, data/ and .env are never touched), reinstalls and restarts.
# If the bot is not running afterwards, the previous code goes back and the deploy fails.
# install.sh copies this file to /usr/local/sbin, so a change here takes effect from the next deploy.
set -eu
APP=/opt/wechat-bot
PREV=/opt/wechat-bot.previous

sha="${SSH_ORIGINAL_COMMAND:-}"
case "$sha" in *[!0-9a-f]* | "") echo "expected a commit SHA, got '$sha'" >&2; exit 2 ;; esac
[ "${#sha}" -eq 40 ] || { echo "expected a 40-character commit SHA" >&2; exit 2; }

new=$(mktemp -d /opt/wechat-bot.incoming.XXXXXX)
trap 'rm -rf "$new"' EXIT
tar -xzf - -C "$new" --no-same-owner --no-same-permissions
# rsync -a copies the source directory mode too. mktemp creates 700, which would lock wxbot out of APP.
chmod 755 "$new"
[ -f "$new/wxbot/__init__.py" ] && [ -f "$new/deploy/install.sh" ] || { echo "the archive is not this repository" >&2; exit 3; }

sync() { rsync -a --delete --exclude /venv --exclude /data --exclude /.env --exclude .venv --exclude .git \
  --exclude __pycache__ --exclude .pytest_cache "$1/" "$2/"; }
up() { sh "$APP/deploy/install.sh" && systemctl restart wechat-bot && sleep 8 && systemctl is-active --quiet wechat-bot; }

mkdir -p "$PREV"
sync "$APP" "$PREV"
sync "$new" "$APP"
echo "$sha" > "$APP/DEPLOYED_COMMIT"
if up; then
  echo "deployed $sha"
  exit 0
fi
echo "the bot did not come up on $sha, putting the previous code back" >&2
sync "$PREV" "$APP"
up || echo "the previous code did not come up either, look at: journalctl -u wechat-bot -n 50" >&2
exit 1
