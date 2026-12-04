#!/usr/bin/env bash
set -euo pipefail

# Run on installed Ubuntu: sudo bash deploy_arc_workspaces.sh
# Optional: WARKO_REPO=https://github.com/owner/warko.git sudo -E bash deploy_arc_workspaces.sh

[[ $EUID -eq 0 ]] || { echo 'Run with sudo' >&2; exit 1; }
if grep -q '/casper/vmlinuz' /proc/cmdline; then
  echo 'Boot installed Ubuntu first. The live USB workspace is temporary.' >&2
  exit 1
fi
operator=${SUDO_USER:-}
[[ -n "$operator" && "$operator" != root ]] || { echo 'Run as a normal user with sudo' >&2; exit 1; }
operator_home=$(getent passwd "$operator" | cut -d: -f6)
[[ -d "$operator_home" ]] || { echo 'User home not found' >&2; exit 1; }

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  git openssh-server python3 python3-venv python3-pip python3-dev build-essential

root_dir="$operator_home/workspaces"
arc_dir="$root_dir/arc"
warko_dir="$root_dir/warko"
shared_dir="$root_dir/shared"
legacy_dir="$operator_home/arkos-loci-repos"
install -d -o "$operator" -g "$operator" "$root_dir" "$shared_dir"
for path in models/arc models/rtx models/shared datasets cache/huggingface logs; do
  install -d -o "$operator" -g "$operator" "$shared_dir/$path"
done
install -d -o "$operator" -g "$operator" "$legacy_dir"

migrate_checkout() {
  local name=$1 target=$2 old="$legacy_dir/$1"
  if [[ -d "$old" && ! -L "$old" ]]; then
    [[ ! -e "$target" ]] || { echo "Both $old and $target exist. Resolve them manually." >&2; exit 1; }
    mv "$old" "$target"
    ln -s "$target" "$old"
  fi
}
migrate_checkout arc "$arc_dir"
migrate_checkout warko "$warko_dir"

if [[ ! -d "$arc_dir/.git" ]]; then
  [[ ! -e "$arc_dir" ]] || { echo "Arc target exists but is not a Git checkout: $arc_dir" >&2; exit 1; }
  sudo -u "$operator" git clone --branch codex/nexos-sonnet-5-failover \
    https://github.com/arko-sanyal-loci/arc.git "$arc_dir"
  [[ -e "$legacy_dir/arc" ]] || ln -s "$arc_dir" "$legacy_dir/arc"
fi
if [[ -n ${WARKO_REPO:-} && ! -e "$warko_dir" ]]; then
  sudo -u "$operator" git clone "$WARKO_REPO" "$warko_dir"
fi
install -d -o "$operator" -g "$operator" "$warko_dir"

sudo -u "$operator" python3 -m venv "$arc_dir/.venv"
if [[ -f "$arc_dir/requirements.txt" ]]; then
  sudo -u "$operator" "$arc_dir/.venv/bin/pip" install -r "$arc_dir/requirements.txt"
else
  sudo -u "$operator" "$arc_dir/.venv/bin/pip" install fastapi uvicorn aiohttp pydantic
fi

install -d -m 700 /etc/arc
cat > /etc/systemd/system/arc.service <<UNIT
[Unit]
Description=Arc inference and API
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=$operator
WorkingDirectory=$arc_dir
Environment=ARC_PORT=7860
Environment=HF_HOME=$shared_dir/cache/huggingface
EnvironmentFile=-/etc/arc/arc.env
ExecStart=$arc_dir/.venv/bin/python -m uvicorn app.server:app --host 127.0.0.1 --port 7860
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now ssh.service
systemctl enable --now arc.service

printf '\nWorkspaces at %s\n' "$root_dir"
printf 'Arc status: '
systemctl is-active arc.service
printf 'SSH status: '
systemctl is-active ssh.service
printf 'Network devices:\n'
nmcli -t -f DEVICE,TYPE,STATE device status || true
printf 'The Nexos key belongs in /etc/arc/arc.env (mode 600), after verifying your workspace model ID.\n'
