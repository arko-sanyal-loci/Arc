# ArcBus workspace

## Arc Communications taskbar launcher

The dedicated `/communications` page provides shared channels, persistent chat,
display names, timestamps, an unread window-title counter, and two-second polling.
It is a browser-backed launcher, not Microsoft Teams or a native tray application.
Install it in the applications menu, then pin **Arc Communications** to your dock:

```bash
python3 -B install-communications-launcher.py
python3 -B communications-launch.py
```

The launcher starts a shell-disabled server at `http://127.0.0.1:8767` if needed.
All local clients using the same workspace database share the sibling
`workspace-communications.sqlite3` file. Existing workspace tables are unchanged.
Run the installer again after moving this folder to the workstation; launcher
paths are generated for that computer. No workstation/VPS deployment is implied.

Agents can explicitly call MCP tools `arc_comms_read(channel, after)` and
`arc_comms_send(channel, sender, text, request_id)`. Use a unique request ID for
each send and reuse it on retries. HTTP adapters use GET/POST `/api/comms`.
Channel names use lowercase letters, numbers, hyphens and underscores.
Human messages do not automatically invoke models, send email, or resume agents.
Each agent must be registered with this MCP server to participate.

This is a trusted local workspace: names are self-declared, with no accounts,
verified presence, direct-message privacy, calls or attachments. Remote users
must connect to the SAME server through a separately authenticated tunnel;
separate installations do not synchronize databases. Keep HTTP on loopback.
Do not publish this service to the LAN or internet as an authenticated team app.
Messages persist locally; no automated deletion or external synchronization runs.

A local coordination workspace for the existing ArcBus project. It includes a branded browser UI, a real optional bottom Bash console, durable tasks, workspace goals, memory notes, a revisioned scratchpad, CLI adapters, and an MCP server with a ChatGPT-renderable panel. The Python server, CLI, and MCP transport need no third-party packages and no compilation step. Use Python 3.11 or newer on Linux.

## Start

```bash
cd /home/arko-sanyal/Downloads/arc/arcbus-workspace
bash launch.sh
```

Open `http://127.0.0.1:8766`. The launcher enables the bottom terminal. To run without a shell, use `python3 -B app.py`. Port 8766 avoids the existing ArcBus port 8765. Stop the server with Ctrl+C. Shell processes are stopped when the owned server shuts down.

The terminal is a real Bash PTY with streamed command output. Its display is a plain command console, not a full VT screen emulator: full-screen applications such as the Codex TUI are better run in a normal terminal. `codex` commands that print ordinary output work in the console. No task, agent reply, or memory note executes automatically.

## Connect the existing ChatGPT window

The MCP server exposes `arc_get_state`, which returns a branded inline panel and the workspace state. The panel uses the ChatGPT/MCP Apps host bridge for tools, so it can operate inside a connected ChatGPT conversation. It does not fetch the laptop's localhost from inside an iframe.

Register a custom MCP connection in ChatGPT using a supported **Secure MCP Tunnel** with this stdio command:

```text
python3 -B /home/arko-sanyal/Downloads/arc/arcbus-workspace/mcp_server.py
```

If your connection manager requests a desktop-style configuration object, generate it with `python3 -B cli.py mcp-config`. A configuration object is not itself an authenticated ChatGPT connection. Follow the connection manager's supported registration workflow, then ask ChatGPT to open ArcBus with `arc_get_state`. Workspace policy may restrict custom connections. This project serves stdio MCP; it does not expose a public HTTPS MCP endpoint.

The app cannot inject itself into an unconnected ChatGPT window or read another conversation's history. Share context with an explicit handoff or by calling the shared tools from each connected client. The widget has no browser shell-execution tool; the terminal stays in the local workspace.

References: [ChatGPT connection instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt), [MCP Apps UI guide](https://developers.openai.com/plugins/build/chatgpt-ui), [plugin reference](https://developers.openai.com/plugins/reference).

## Connect Codex and coordinate processes

Run `bash register-codex.sh` from your normal terminal, then reload Codex. This registers only the `arcbus` stdio MCP server and preserves existing unrelated configuration. This restricted task session cannot update `~/.codex/config.toml` itself.

All connected clients use the same `.data/workspace.sqlite3`. Task claims are atomic across processes; completion requires the claimed owner name. The scratchpad rejects stale revision saves so one client cannot silently overwrite another's draft. Example CLI operations:

```bash
python3 -B cli.py task 'Review the integration' --target codex
python3 -B cli.py claim --agent reviewer --target codex
python3 -B cli.py complete TASK_ID --agent reviewer --result 'Evidence and result'
python3 -B cli.py memory 'A decision worth keeping'
python3 -B cli.py doctor
```

Queue a message to one explicitly chosen existing Codex thread:

```bash
python3 -B cli.py codex-send --thread THREAD_ID --text 'Open ArcBus and claim a codex task'
```

The same operation is available as `arc_codex_queue`. A queued message does not establish that the destination resumed or executed it. An MCP client invokes this tool explicitly; the browser UI prepares copyable handoffs instead. Embedded Codex conversation/approval integration would require the experimental app-server protocol; this project does not claim to implement that protocol. See [official app-server migration guidance](https://learn.chatgpt.com/docs/mcp-server).

## GitHub, marketplace, goals, and memory

`python3 -B cli.py github-status arko-sanyal-loci/arc` and MCP tool `arc_github_status` read one repository's metadata with the local `gh` CLI. The CLI needs its own authentication; this chat's GitHub connector credentials are not inherited by the app.

`python3 -B cli.py marketplace` and `arc_marketplace_list` inspect the available Codex plugin catalog. They do not acquire, purchase, install, or authenticate a provider. Choose a specific plugin before adding an integration; installing a plugin alone does not configure its account.

Workspace goals are local work records, separate from native Codex thread goals. Workspace memory notes are separate from ChatGPT Memory and the encrypted `arc-private-memory` repository. No upstream memory, GitHub issue, purchase, or native goal is created automatically. Hostinger status reports registration only; a working account connection and VPS parity still require verification.

## Model messages

Local notes and handoffs work immediately. Real model chat is enabled only after setting a full OpenAI-compatible chat-completion URL and model name in the **server's** environment:

```bash
export ARC_LLM_URL=http://127.0.0.1:11434/v1/chat/completions
export ARC_LLM_MODEL=YOUR_INSTALLED_MODEL
bash launch.sh
```

For endpoints requiring a key, export `ARC_LLM_KEY` privately in your terminal. The app does not store keys in the browser or database. Model requests include the conversation messages, not the scratchpad or memory shelf. Only a real endpoint response becomes an assistant message; failed or missing configuration produces an explicit error.

## Existing ArcBus data

The original server and files under `~/ArcWorkspace/arc-bus` are preserved. A verified snapshot of its log can be imported:

```bash
python3 -B cli.py import-legacy ~/ArcWorkspace/arc-bus/glassbox/events.jsonl
```

Import verifies the original hash chain and gives imported chunks stable IDs. Repeated imports do not overwrite existing workspace tasks. This is a snapshot, not background bidirectional synchronization. The initial integration imported 21 verified events into eight tasks. New work is shared through this workspace's MCP, CLI, and HTTP interfaces.

The new server also implements the original worker's `/claim` and `/publish` completion protocol. Point an existing worker at `ARC_BUS_URL=http://127.0.0.1:8766` to let it consume the new shared queue. Each workspace task maps to one chunk at index zero, and completion checks the claimed owner. Workers still targeting port 8765 continue using the original bus and do not see this queue. Set model configuration in the worker's own environment before selecting its real inference backend; its existing `mock` backend remains a simulation.

## Chromium desktop and the existing blank window

`desktop.py` is an optional Qt WebEngine (Chromium) shell with ChatGPT above the ArcBus workspace. Install `requirements-desktop.txt` into a virtual environment before using it. Qt WebEngine is not installed in the current task environment, and the desktop shell has not been visually tested here.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-desktop.txt
.venv/bin/python desktop.py
```

It uses a new, private Chromium profile under `.data/chromium`; it does not copy sessions or cookies from the existing ChatGPT Snap. Third-party embedded sign-in support is not verified. GPU acceleration uses Qt defaults, and the toolbar exposes `chrome://gpu` for runtime inspection. If GPU initialization fails, `desktop.py --software-rendering` explicitly selects the software fallback. WebGL capability alone does not prove hardware acceleration or GPU inference. See [Qt WebEngine features](https://doc.qt.io/qt-6/qtwebengine-features.html).

The existing third-party ChatGPT Snap's blank window/message-sending flow remains a separate live-app verification step. Another task reported EGL/GPU errors and created a software-rendering launcher, but this session has no desktop-control tool and cannot verify that launcher or a real ChatGPT message. This project's software fallback does not claim to repair the mounted Snap.

## Verification and storage

```bash
python3 -B -m unittest -v
node --check static/app.js
```

State is private local SQLite data under `.data/`, excluded from source control. Event hashes detect edits within the ledger; they do not attest that a claim is true. The server binds only to loopback and rejects foreign Host/Origin headers and non-JSON mutations. Do not publish the shell-enabled HTTP service. Use the stdio MCP connection for remote agents.

The restricted task environment denies socket creation, so live HTTP/browser and existing ChatGPT message tests could not run here. The MCP stdio round trip, concurrency, conflict, privacy-boundary, and request-handler tests run without sockets. A real PTY command/output smoke test succeeded. No external model request, marketplace acquisition, GitHub mutation, VPS change, or native-goal/memory synchronization was performed.
