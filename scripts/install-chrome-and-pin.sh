#!/usr/bin/env bash
# Run as the desktop user on the intended Ubuntu/Debian GNOME workstation.
set -euo pipefail
if [ "$(id -u)" -eq 0 ]; then
  echo 'Run as your desktop user, not root; sudo is used only for package installation.' >&2
  exit 1
fi
command -v apt-get >/dev/null
command -v python3 >/dev/null
command -v gsettings >/dev/null
arch=$(dpkg --print-architecture)
case "$arch" in amd64|arm64) ;; *) echo "Unsupported architecture: $arch" >&2; exit 1;; esac
if ! command -v google-chrome-stable >/dev/null; then
  package_dir=$(mktemp -d)
  trap 'rm -rf -- "$package_dir"' EXIT
  python3 - "$arch" "$package_dir/chrome.deb" <<'PY'
import sys,urllib.request
urllib.request.urlretrieve('https://dl.google.com/linux/direct/google-chrome-stable_current_'+sys.argv[1]+'.deb',sys.argv[2])
PY
  test "$(dpkg-deb -f "$package_dir/chrome.deb" Package)" = google-chrome-stable
  test "$(dpkg-deb -f "$package_dir/chrome.deb" Architecture)" = "$arch"
  sudo apt-get install -y "$package_dir/chrome.deb"
fi
google-chrome-stable --version
export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
test -S "/run/user/$(id -u)/bus"
test -f /usr/share/applications/google-chrome.desktop
python3 - <<'PY'
import ast,subprocess,datetime
from pathlib import Path
raw=subprocess.check_output(['gsettings','get','org.gnome.shell','favorite-apps'],text=True).strip()
items=ast.literal_eval(raw.removeprefix('@as '))
if 'google-chrome.desktop' not in items:
    p=Path.home()/'.local/state/arc-desktop-backups'
    p.mkdir(parents=True,exist_ok=True,mode=0o700)
    (p/('favorites-'+datetime.datetime.now().strftime('%Y%m%dT%H%M%S')+'.txt')).write_text(raw+'\n')
    items.append('google-chrome.desktop')
    subprocess.run(['gsettings','set','org.gnome.shell','favorite-apps',repr(items)],check=True)
verified=subprocess.check_output(['gsettings','get','org.gnome.shell','favorite-apps'],text=True)
assert 'google-chrome.desktop' in ast.literal_eval(verified.strip().removeprefix('@as '))
print('Verified: Chrome is pinned for this desktop user.')
PY
