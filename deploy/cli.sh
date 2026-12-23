#!/bin/sh
# Run a wxbot command on the server with the settings the service has:
#   sh /opt/wechat-bot/deploy/cli.sh import-qa qa/mamo-topics.json --replace
# .env is readable by root only, so `sudo -u wxbot ... python -m wxbot` runs on the defaults, vector model included.
# systemd reads the file and drops to wxbot, as it does for wechat-bot.service. Run as root.
set -eu
exec systemd-run --quiet --pipe --wait --collect --uid=wxbot --gid=wxbot \
  -p WorkingDirectory=/opt/wechat-bot -p EnvironmentFile=/opt/wechat-bot/.env -E WXBOT_HOME=/opt/wechat-bot \
  /opt/wechat-bot/venv/bin/python -m wxbot "$@"
