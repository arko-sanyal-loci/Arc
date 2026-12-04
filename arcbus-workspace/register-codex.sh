#!/usr/bin/env bash
# Run in a normal terminal to register this workspace's stdio MCP server.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if codex mcp get arcbus >/dev/null 2>&1; then
  printf 'An arcbus server is already registered; left unchanged. Inspect it with codex mcp get arcbus.\n'
  exit 0
fi
codex mcp add arcbus --env "ARCBUS_DB=$root/.data/workspace.sqlite3" -- python3 -B "$root/mcp_server.py"
printf 'ArcBus registered. Reload your Codex session to load its tools.\n'
