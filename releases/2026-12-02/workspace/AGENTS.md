# Workspace guidance

## Plugin discovery default

For every session, discover relevant connected apps and plugin tools when an external service would help the user task. Prefer available connected tools; search the plugin catalog for missing capabilities before proposing manual workarounds. Use the plugin-management skill when available. Discovery does not authorize installing every plugin, changing permissions, connecting accounts, or unrelated actions. Report missing connections accurately.

## Project layout

- `README.md`, `replay.py`, `shadow_learning_bridge.py`, and `test_replay.py`: offline shadow-learning experiment using synthetic fixtures.
- `arcbus-workspace/`: local Python coordination app, CLI, stdio MCP server, browser UI, and optional desktop shell. Read its `README.md` before changing it.
- `parity-audit/`: collected audit evidence and verification artifacts. Treat historical reports as snapshots, not proof of current service state.
- `ECLIPSE-GUIDE.md`: additional workspace documentation.

## Development and verification

ArcBus's server, CLI, and MCP transport use the Python standard library and require Python 3.11 or newer on Linux. Optional desktop dependencies are listed in `arcbus-workspace/requirements-desktop.txt`.

Run checks appropriate to the changed component:

```bash
# From the workspace root:
python3 -B -m unittest -v

# From arcbus-workspace/:
python3 -B -m unittest -v
node --check static/app.js
```

Run `python3 -B replay.py` from the root when intentionally regenerating the offline experiment results. Preserve the distinction between synthetic fixture outcomes and validated production behavior.

Start ArcBus from `arcbus-workspace/` with `python3 -B app.py`, or `bash launch.sh` to enable its real Bash console. The documented local address is `http://127.0.0.1:8766`.

## Data and integration boundaries

- Preserve local state under `arcbus-workspace/.data/`; do not commit databases, browser profiles, credentials, or private runtime data.
- Keep the shell-enabled HTTP service on loopback. Preserve Host/Origin checks and JSON mutation requirements.
- Preserve task ownership checks, atomic claims, and scratchpad revision conflict handling.
- Workspace goals and memory are local records; do not describe them as native Codex goals or ChatGPT Memory synchronization.
- Plugin registration, account authentication, and verified service operation are separate states. Report only what was actually checked.
- Do not change the original `~/ArcWorkspace/arc-bus` service or external integrations as an incidental part of local development.
- Report verification limitations explicitly, including unavailable sockets, desktop tools, or external credentials.
