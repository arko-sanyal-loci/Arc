# Arc desktop ports: spec

Electron shell around the existing local FastAPI backend (`app/server.py`, `127.0.0.1:7860`). No cloud dependency; outbound providers stay opt-in (`ARC_ALLOW_OUTBOUND`).

## Targets
| OS | Min version | Artifacts |
|---|---|---|
| macOS | 26 (Tahoe)+, arm64 + x64 | `.dmg`, `.tar.gz` |
| Windows | 10+, x64 (arm64 optional) | NSIS `.exe`, `.zip` |
| Ubuntu | current LTS+ | `.deb`, `.tar.gz` |
| Fedora | current+ | `.rpm`, `.tar.gz` |
| Arch | rolling | `.tar.gz` + `PKGBUILD` (builds from the tarball) |

## Architecture
- Electron main: spawns the backend as a child process bound to 127.0.0.1 on a free port, waits for `/health`, loads the UI, kills the child on quit. `contextIsolation` on, `nodeIntegration` off, no remote content.
- Backend packaging: PyInstaller one-folder sidecar per OS/arch (no system Python needed). Keep the venv-free dev path.
- Config/data in per-OS user dirs (`~/Library/Application Support/Arc`, `%APPDATA%/Arc`, `$XDG_CONFIG_HOME/arc`); secrets only via env or OS keychain, never bundled.
- GPU: RTX via CUDA, Arc B70 via XPU on Linux/Windows; macOS uses Metal/CPU backends. Detection at runtime, fail soft to CPU.
- Tool policy defaults unchanged: destructive tools, SSH, workspace roots all off until configured.

## Build and signing
- `electron-builder` with per-target configs; CI matrix (macos-latest, windows-latest, ubuntu-latest; Fedora/Arch via containers).
- Release artifacts signed with cosign (see `docs/SIGNING.md`) plus SHA256SUMS. macOS notarization and Windows Authenticode need paid/verified identities; ship unsigned-but-cosign-verified until decided.

## Acceptance
Each artifact installs, launches, passes `/health`, runs `/api/chat` against a local stub model, and quits without orphan processes.

## Open items
Pick a license; confirm backend pins (fastapi, aiohttp, pyyaml) bundle cleanly under PyInstaller on all five OSes.
