# Arc on a private Hostinger VPS

The Control Center is a separate FastAPI process on port 7861. It reads live
CPU, memory, disk, network, and available GPU sensors from **the VPS running
it**. It checks the local Arc chat service and Ollama model list. It reports a
missing GPU or model as missing; it does not mirror workstation sensors.

## Deployment prerequisites

Inspect the chosen VPS first: operating system, RAM, CPU, disk free space,
running services, and GPU availability. Choose the chat model only after that
inventory. `nomic-embed-text` is an embedding model, not a chat model. If a
small chat model fits, pull and smoke-test it separately with Ollama, then set
`LOCI_LOCAL_MODEL` to its exact installed name. Arc model training requires
actual weights, data, and a trainer; the current synthetic A/B tests and LoRA
scaffold do not produce trained Arc weights.

From a checkout on the VPS, run `bash scripts/vps_preflight.sh` as its normal
service user. It writes a private report under ignored `work/` and makes no
changes to drivers, models, or services. Use that report to choose a model
and decide which filesystem should hold weights and caches.

For the Python app, use Python 3.11+ in a virtual environment:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-control-center.txt
```

Run the chat app and monitor as two separate processes. Both default to
`127.0.0.1`; keep Ollama on loopback too. Example development commands:

```sh
.venv/bin/uvicorn app.server:app --host 127.0.0.1 --port 7860
.venv/bin/uvicorn app.control_center:app --host 127.0.0.1 --port 7861
```

From your workstation, use an SSH tunnel to reach the internal GUI:

```sh
ssh -L 7861:127.0.0.1:7861 YOUR_VPS_USER@YOUR_VPS_HOST
```

Open `http://127.0.0.1:7861` on the workstation while the tunnel is running.
The SSH login is the access boundary in this setup. For a public reverse proxy,
configure TLS and authentication first; a public endpoint is outside this
private deployment plan.

## Key storage

Do not put provider keys in Git, YAML, browser local storage, command-line
arguments, or the GUI. Arc accepts `ARC_NEXOS_KEY_FILE`, `ARC_XAI_KEY_FILE`,
and `ARC_ANTHROPIC_KEY_FILE`
as private files, with environment variables as a fallback. For the monitor,
`ARC_CONTROL_TOKEN_FILE` is a private file; its token is entered into the page
only in browser memory and is never sent to the config endpoint's response.
The monitor accepts requests without a token only from loopback, for SSH-tunnel
use. A non-loopback bind requires a token.

With systemd, use `LoadCredential=` to give each service its own read-only
credential files and set `*_FILE` to the resulting `%d/NAME` path. Keep
nonsecret settings in a separate `EnvironmentFile=`. Restrict each service to
the minimum filesystem paths it needs. Do not copy a workstation `.env` onto
the VPS. Restart the affected service after rotating a credential and verify
the old token fails.

For the local agent route, put each agent token and its allowed project/Locus
IDs in a 0600 JSON credential file and set `ARC_AGENT_CREDENTIALS_FILE` to its
path. Keep this file outside Git; systemd `LoadCredential=` is suitable. The
environment JSON alternative is intended for development.

## Compression

Arc uses the LOCI TF-IDF compressor on older conversation turns when the
estimated context exceeds `ARC_CONTEXT_BUDGET_TOKENS` (default 4096). System
text and the latest user message stay exact. If those protected messages alone
exceed the budget, Arc returns an error instead of silently truncating them.
The existing `max_tokens` request field bounds replies; `ARC_OUTPUT_TOKEN_CAP`
adds a server cap (default 4096). These are approximate token budgets, so the
selected model's actual tokenizer and context window still need a live test.

The HTTP API also accepts bounded `Content-Encoding: gzip` request bodies and
can return `Content-Encoding: gzip` to clients that advertise support. Invalid
gzip is rejected; compressed bodies over 2 MiB or expanded bodies over 8 MiB
are rejected. WebSocket frames use their normal streaming format.

## Current module status

| Component | Current state |
| --- | --- |
| Chat interface | FastAPI REST and WebSocket routes exist. |
| Scratchpad | Request-local and wired into a bounded tool loop. |
| Tool calls | Scratch write/read/clear, calculator, and health in REST/MCP chat; no arbitrary filesystem tool. |
| Browser tool | Opt-in bounded public HTTPS text fetch with `ARC_BROWSER_FETCH_ENABLED=1`; no JavaScript. |
| Claude | Native text and tool-call adapter; needs a real credential and live test. |
| Response cache | Agent-scoped exact response cache for trusted deterministic internal requests. Encrypted offline redundancy is opt-in via `ARC_AGENT_RESPONSE_CACHE_DIR`; no VPS synchronization yet. The public chat API does not accept an agent identity. |
| Control Center | Separate read-only app; refreshes every two seconds. |
| GPU telemetry | NVIDIA `nvidia-smi` and limited Intel sysfs readings where available. |
| Model training | No verified trained Arc weight artifact in this repository. |

The deployment gate is a passing inference request against the actual
installed model, a private GUI reachable through the tunnel, and telemetry
that matches the VPS inventory. Keep the previous service version available
for rollback and preserve logs if a health check fails.
