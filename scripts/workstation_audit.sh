#!/usr/bin/env bash
# Run on the installed Ubuntu workstation as its usual user.
# Read-only by default; --sync fast-forwards clean Git checkouts only.
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
  echo "Run as your usual Ubuntu user, without sudo." >&2
  exit 1
fi
root_type=$(findmnt -n -o FSTYPE --target / 2>/dev/null || true)
case "$root_type" in
  overlay|aufs|tmpfs|"") echo "Boot installed Ubuntu first; this is a live/container root ($root_type)." >&2; exit 1 ;;
esac

mode=${1:-report}
if [ "$mode" != report ] && [ "$mode" != --sync ]; then
  echo "Usage: $0 [--sync]" >&2
  exit 2
fi

desktop=$(xdg-user-dir DESKTOP 2>/dev/null || true)
desktop=${desktop:-"$HOME/Desktop"}
github_dir="$desktop/GitHub"
[ -d "$github_dir" ] || github_dir="$desktop/github"
codex_dir="$desktop/Codex"
mkdir -p "$codex_dir/reports"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
report="$codex_dir/reports/workstation-$stamp.md"

{
  printf '# Workstation inventory — %s UTC\n\n' "$stamp"
  printf 'Mode: `%s` · root filesystem: `%s`\n\n' "$mode" "$root_type"
  printf '## Drive capacity\n\n```text\n'
  df -hT "$HOME" "$desktop" "$github_dir" 2>/dev/null || df -hT "$HOME"
  printf '\n'
  lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS 2>/dev/null || true
  printf '```\n\n'
  printf '## Desktop and repository sizes\n\n```text\n'
  du -sh "$desktop" "$github_dir" "$codex_dir" 2>/dev/null || true
  printf '```\n\n'
  printf '## Snap-named folders on Desktop\n\n'
  if [ -d "$desktop" ]; then
    while IFS= read -r -d '' folder; do
      printf -- '- `%s` — ' "$folder"
      du -sh "$folder" 2>/dev/null | cut -f1 || printf 'size unavailable\n'
    done < <(find "$desktop" -maxdepth 3 -type d \( -iname '*snap*' -o -iname '*snapshot*' \) -print0)
  fi
  printf '\nUbuntu Snap app data (`~/snap`) is application managed; leave it in place.\n\n'
  printf '## GitHub checkouts\n\n'
  if [ -d "$github_dir" ]; then
    while IFS= read -r -d '' marker; do
      repo=${marker%/.git}
      branch=$(git -C "$repo" branch --show-current 2>/dev/null || true)
      upstream=$(git -C "$repo" rev-parse --abbrev-ref '@{upstream}' 2>/dev/null || true)
      dirty=$(git -C "$repo" status --porcelain=v1 --untracked-files=normal 2>/dev/null || true)
      state=clean
      [ -z "$dirty" ] || state=dirty
      printf -- '- `%s` · branch `%s` · upstream `%s` · %s' "$repo" "${branch:-detached}" "${upstream:-none}" "$state"
      if [ "$mode" = --sync ]; then
        if [ "$state" != clean ] || [ -z "$branch" ] || [ -z "$upstream" ]; then
          printf ' · skipped\n'
        elif git -C "$repo" fetch --prune >/dev/null 2>&1 && git -C "$repo" merge --ff-only '@{upstream}' >/dev/null 2>&1; then
          printf ' · fast-forward checked\n'
        else
          printf ' · fetch or fast-forward failed; inspect manually\n'
        fi
      else
        printf '\n'
      fi
    done < <(find "$github_dir" -maxdepth 4 \( -type d -o -type f \) -name .git -print0)
  else
    printf 'No Desktop/GitHub folder is mounted here.\n'
  fi
  printf '\n## ChatGPT desktop app\n\n'
  version=$(dpkg-query -W -f='${Status} ${Version}' chatgpt 2>/dev/null || true)
  printf 'Package: %s\n' "${version:-not detected}"
  if [[ "$version" == "install ok installed "* ]] && [ -x /usr/bin/chatgpt ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    if ! pgrep -u "$(id -u)" -f '(^|/)chatgpt' >/dev/null; then
      nohup /usr/bin/chatgpt </dev/null >/dev/null 2>&1 &
    fi
    app_open=no
    for _ in $(seq 1 60); do
      if pgrep -u "$(id -u)" -f '(^|/)chatgpt' >/dev/null; then app_open=yes; break; fi
      sleep 2
    done
    printf 'App process detected: %s\n' "$app_open"
  else
    printf 'No graphical ChatGPT app can be launched in this session.\n'
  fi
  printf '\nOpen ChatGPT desktop: Arc profile > Computers/Devices > Allow access.\n'
  printf 'That step must be approved in the desktop app; this script does not grant access.\n\n'
  printf '## VS Code Copilot\n\n'
  if command -v code >/dev/null; then
    extensions=$(code --list-extensions 2>/dev/null || true)
    if printf '%s\n' "$extensions" | grep -qx 'GitHub.copilot'; then printf 'Copilot extension: installed\n'; else printf 'Copilot extension: missing\n'; fi
    if printf '%s\n' "$extensions" | grep -qx 'GitHub.copilot-chat'; then printf 'Copilot Chat extension: installed\n'; else printf 'Copilot Chat extension: missing\n'; fi
  else
    printf 'VS Code command not found.\n'
  fi
  settings="$HOME/.config/Code/User/settings.json"
  if [ -f "$settings" ]; then
    printf 'User settings file exists; Copilot settings keys (values hidden):\n'
    if command -v rg >/dev/null; then
      rg -o '"github\.copilot[^" ]*"' "$settings" | sort -u || true
    else
      grep -oE '"github\.copilot[^" ]*"' "$settings" | sort -u || true
    fi
  fi
  printf 'Extension presence does not prove sign-in or completion works; test inside VS Code.\n'
} > "$report"

printf 'Saved inventory: %s\n' "$report"
printf 'Review it, then share it in this chat so I can plan safe drive and snap-folder organization.\n'
