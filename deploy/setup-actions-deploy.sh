#!/bin/sh
# Run once on the laptop, from this repo, with the mcs21-vps SSH alias and gh logged in.
# Makes a key used only for deploying, lets it run nothing but deploy/receive.sh on the VPS,
# and puts it in the repository secrets for .github/workflows/deploy.yml. Run again to replace the key.
set -eu
cd "$(dirname "$0")/.."
REPO=Waldo0926/wechat-bot
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

host=$(ssh -G mcs21-vps | awk '$1=="hostname"{print $2}')
port=$(ssh -G mcs21-vps | awk '$1=="port"{print $2}')
ssh-keygen -q -t ed25519 -N "" -C wechat-bot-actions -f "$tmp/key"
ssh-keyscan -p "$port" "$host" 2>/dev/null > "$tmp/known_hosts"
[ -s "$tmp/known_hosts" ] || { echo "ssh-keyscan found no host key" >&2; exit 1; }

scp -q deploy/receive.sh mcs21-vps:/tmp/wechat-bot-receive
line="command=\"/usr/local/sbin/wechat-bot-receive\",restrict $(cat "$tmp/key.pub")"
ssh mcs21-vps "set -e
  command -v rsync >/dev/null
  install -m 755 /tmp/wechat-bot-receive /usr/local/sbin/wechat-bot-receive && rm /tmp/wechat-bot-receive
  touch /root/.ssh/authorized_keys
  grep -v ' wechat-bot-actions\$' /root/.ssh/authorized_keys > /root/.ssh/authorized_keys.new || true
  echo '$line' >> /root/.ssh/authorized_keys.new
  chmod 600 /root/.ssh/authorized_keys.new && mv /root/.ssh/authorized_keys.new /root/.ssh/authorized_keys"

gh secret set DEPLOY_HOST -R "$REPO" --body "$host"
gh secret set DEPLOY_PORT -R "$REPO" --body "$port"
gh secret set DEPLOY_SSH_KEY -R "$REPO" < "$tmp/key"
gh secret set DEPLOY_KNOWN_HOSTS -R "$REPO" < "$tmp/known_hosts"

# The key must not open a shell: anything but a SHA is refused by receive.sh.
if ssh -i "$tmp/key" -p "$port" -o IdentitiesOnly=yes -o BatchMode=yes -o UserKnownHostsFile="$tmp/known_hosts" \
    "root@$host" "echo shell" </dev/null 2>&1 | grep -q "expected a commit SHA"; then
  echo "Done. The key can only deploy. Merging to main now deploys; Actions > deploy > Run workflow deploys main by hand."
else
  echo "The key is in place but the forced command did not answer as expected. Check /root/.ssh/authorized_keys." >&2
  exit 1
fi
