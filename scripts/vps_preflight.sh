#!/usr/bin/env bash
# Read-only inventory for the selected VPS. Run there as its service user.
set -euo pipefail
set -C
umask 077

if [ "$#" -gt 1 ]; then
  echo "Usage: $0 [report-path]" >&2
  exit 2
fi

stamp=$(date -u +%Y%m%dT%H%M%SZ)
report=${1:-"work/vps-preflight-$stamp.md"}
if [ -e "$report" ]; then
  echo "Refusing to overwrite existing report: $report" >&2
  exit 2
fi
mkdir -p "$(dirname "$report")"

{
  printf '# Arc VPS preflight — %s UTC\n\n' "$stamp"
  printf 'Host: `%s` · user: `%s` · kernel: `%s` · architecture: `%s`\n\n' \
    "$(hostname)" "$(id -un)" "$(uname -r)" "$(uname -m)"
  printf '## Operating system\n\n```text\n'
  if [ -r /etc/os-release ]; then
    sed -n '/^PRETTY_NAME=/p; /^VERSION_ID=/p' /etc/os-release
  fi
  printf 'Root filesystem: '
  findmnt -n -o FSTYPE --target / 2>/dev/null || printf 'unknown\n'
  printf '```\n\n## CPU and memory\n\n```text\n'
  lscpu 2>/dev/null | sed -n '/^Architecture:/p; /^CPU(s):/p; /^Model name:/p; /^Thread(s) per core:/p' || true
  free -h 2>/dev/null || true
  printf '```\n\n## Storage and mount points\n\n```text\n'
  df -hT 2>/dev/null || true
  lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS 2>/dev/null || true
  printf '```\n\n## GPU detection\n\n```text\n'
  if command -v lspci >/dev/null; then
    lspci 2>/dev/null | grep -Ei 'vga|3d controller|display controller' || true
  fi
  if command -v nvidia-smi >/dev/null; then
    nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>/dev/null || true
  fi
  if [ -d /dev/dri ]; then
    ls -l /dev/dri 2>/dev/null || true
  fi
  printf '```\n\n## Installed runtime and local listeners\n\n```text\n'
  for program in python3 git ollama; do
    if command -v "$program" >/dev/null; then
      case "$program" in
        python3) python3 --version 2>&1 ;;
        git) git --version 2>&1 ;;
        ollama) ollama --version 2>&1 ;;
      esac
    else
      printf '%s: missing\n' "$program"
    fi
  done
  if command -v ss >/dev/null; then
    ss -ltn 2>/dev/null | grep -E '(^State|:(7860|7861|11434)([[:space:]]|$))' || true
  fi
  printf '```\n\n## Ollama model names on loopback\n\n'
  if command -v curl >/dev/null && command -v python3 >/dev/null; then
    curl -fsS --max-time 3 http://127.0.0.1:11434/api/tags 2>/dev/null |
      python3 -c 'import json,sys; d=json.load(sys.stdin); [print("-", m.get("name", "")) for m in d.get("models", [])]' \
      2>/dev/null || printf 'Ollama is not reachable on loopback.\n'
  else
    printf 'curl or Python is unavailable.\n'
  fi
  printf '\nThis report is an inventory. It does not install drivers, pull models, or change services.\n'
} > "$report"

printf 'Saved private VPS preflight: %s\n' "$report"
