#!/usr/bin/env bash
# Read-only GPU and local-folder inventory for installed Ubuntu.
set -euo pipefail
set -C
umask 077

if [ "$(id -u)" -eq 0 ]; then
  echo 'Run as your usual Ubuntu user, without sudo.' >&2
  exit 1
fi
root_type=$(findmnt -n -o FSTYPE --target / 2>/dev/null || true)
case "$root_type" in
  overlay|aufs|tmpfs|"")
    echo "Run on installed Ubuntu, not a live USB or container (root: $root_type)." >&2
    exit 1 ;;
esac

desktop=$(xdg-user-dir DESKTOP 2>/dev/null || true)
desktop=${desktop:-"$HOME/Desktop"}
github_dir="$desktop/GitHub"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
report_dir="$desktop/Codex/reports"
mkdir -p "$report_dir"
report="$report_dir/gpu-access-$stamp.txt"

{
  printf 'GPU and folder access report — %s UTC\n' "$stamp"
  printf 'OS: '
  if [ -r /etc/os-release ]; then
    . /etc/os-release
    printf '%s\n' "${PRETTY_NAME:-unknown}"
  else
    printf 'unknown\n'
  fi
  printf 'Kernel: %s | root filesystem: %s\n' "$(uname -r)" "$root_type"
  printf 'User: %s | groups: %s\n' "$(id -un)" "$(id -nG)"
  printf 'Display: %s | Wayland: %s\n' "${DISPLAY:+present}" "${WAYLAND_DISPLAY:+present}"

  printf '\nPCI display devices and kernel drivers:\n'
  if command -v lspci >/dev/null; then
    lspci -nnk | awk '/VGA compatible controller|3D controller|Display controller/ {show=1; lines=0} show {print; lines++} lines==4 {show=0}' || true
  else
    printf 'lspci unavailable\n'
  fi

  printf '\nLoaded GPU modules:\n'
  if command -v lsmod >/dev/null; then
    lsmod | grep -E '^(nvidia|nvidia_drm|nvidia_modeset|xe|i915)[[:space:]]' || printf 'none detected\n'
  else
    printf 'lsmod unavailable\n'
  fi

  printf '\nGPU device nodes:\n'
  for node in /dev/dri/renderD* /dev/nvidia[0-9]* /dev/nvidiactl /dev/nvidia-uvm; do
    if [ -e "$node" ]; then ls -l "$node"; fi
  done

  printf '\nNVIDIA status (read-only):\n'
  if command -v nvidia-smi >/dev/null; then
    timeout 8s nvidia-smi --query-gpu=name,pci.bus_id,driver_version,memory.total,memory.used,utilization.gpu \
      --format=csv,noheader 2>&1 || printf 'nvidia-smi failed or timed out\n'
  else
    printf 'nvidia-smi unavailable\n'
  fi

  printf '\nIntel compute discovery (read-only):\n'
  if command -v xpu-smi >/dev/null; then
    timeout 8s xpu-smi discovery 2>&1 || printf 'xpu-smi failed or timed out\n'
  elif command -v sycl-ls >/dev/null; then
    timeout 8s sycl-ls 2>&1 || printf 'sycl-ls failed or timed out\n'
  else
    printf 'xpu-smi and sycl-ls unavailable; PCI and /dev/dri checks above still apply\n'
  fi

  printf '\nSelected installed GPU packages:\n'
  if command -v dpkg-query >/dev/null; then
    dpkg-query -W -f='${binary:Package} ${Version}\n' \
      'nvidia-driver-*' 'nvidia-utils-*' 'intel-level-zero-gpu' 'intel-opencl-icd' \
      2>/dev/null || true
  fi

  printf '\nLocal folder visibility for this Ubuntu user:\n'
  printf 'Desktop: %s\nGitHub folder: %s\n' "$desktop" "$github_dir"
  for folder in "$desktop" "$github_dir"; do
    if [ -d "$folder" ]; then
      printf '%s | read=%s write=%s traverse=%s\n' "$folder" \
        "$([ -r "$folder" ] && echo yes || echo no)" \
        "$([ -w "$folder" ] && echo yes || echo no)" \
        "$([ -x "$folder" ] && echo yes || echo no)"
      ls -ld "$folder"
    else
      printf '%s | missing\n' "$folder"
    fi
  done

  printf '\nChatGPT app package and command:\n'
  dpkg-query -W -f='${Status} ${Version}\n' chatgpt 2>/dev/null || printf 'Debian package not detected\n'
  command -v chatgpt || true
  printf '\nThis report checks local visibility only. It does not grant ChatGPT/Codex access, install drivers, or start compute jobs.\n'
} > "$report"

printf 'Saved private report: %s\n' "$report"
printf 'Attach the report in this chat after reviewing it.\n'
