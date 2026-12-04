# Arc chat tool calls

`POST /api/chat` sends five OpenAI-compatible function schemas to the selected
provider: `scratch_write`, `scratch_read`, `scratch_clear`, `arc_calculate`, and
`arc_tool_health`. The server replays assistant tool calls and matching tool
results for up to three tool rounds, four calls per round, and eight calls per
request. Token and latency totals include all completion calls.

Scratch notes are in process memory and scoped to one chat request. A kernel
note is included in later model calls during that request. The calculator
accepts two finite numbers and add, subtract, multiply, or divide. The health
tool reports dispatcher availability only.

The allowlist is checked again at dispatch time, so a model response cannot
invoke registered browser or calendar tools through this chat path. Tool
arguments and scratch values are size bounded. Invalid arguments return tool
errors; a limit breach ends the request with an error.

`arc_chat` on the existing `/mcp` endpoint uses the same REST chat path. The
WebSocket streaming route does not run tools. Filesystem read/write, shell,
public browser fetch, and arbitrary MCP client calls are not exposed in this
initial loop.
