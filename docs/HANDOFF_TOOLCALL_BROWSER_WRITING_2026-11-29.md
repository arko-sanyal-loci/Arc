# Arc Tool-Call, Browser, and Writing Integration Handoff

Date: 2026-11-29
Target repository: `arko-sanyal-loci/arc`
Working branch: `codex/chromium-research-tools-2026-11-29`

## Authority and safety

The user authorizes a read-only Hostinger/VPS inspection followed by repository implementation through a reviewed branch/PR. Do not restart services, modify the VPS, expose credentials, print environment-variable values, copy cookies/tokens, or deploy until the user separately approves the verified change set.

Preserve Arc's existing documentation structure. Extend it; do not replace it or pull it backward into an older layout.

## 1. Connect the official Hostinger MCP

The official server is named `hostinger` at:

`https://mcp.hostinger.com`

A separate Codex session already completed registration and browser authorization. Verify rather than re-authenticating:

- confirm the `hostinger` MCP server is present;
- call Hostinger `search` for “list VPS”;
- execute the returned read-only operation;
- confirm that callable Hostinger tools work before claiming success.

If the server is registered but tools are absent, restart/open a fresh Codex session. Never paste an API token into chat or a file.

## 2. Locate Arc on the VPS, read-only

Identify the running Billo VPS from Hostinger. Use connector operations that inspect VPS state or execute read-only commands. Do not reveal secrets.

Collect:

- hostname, OS and current UTC time;
- running systemd services whose names/descriptions mention Arc, LOCI, Ollama, inference, MCP or coordination;
- running containers and images;
- listening TCP ports and owning processes;
- relevant process command lines, users and working directories;
- Arc/LOCI Git worktrees and current commit/branch;
- service unit paths and non-secret launch arguments;
- active model names and endpoints without keys;
- documentation roots;
- whether `core/tool_dispatcher.py`, `core/ethics_gate.py`, `core/scratchpad.py` and browser tooling match GitHub.

Safe commands include `hostnamectl`, `systemctl list-units --type=service`, `systemctl cat <identified-unit>`, `ps`, `ss -lntp`, `docker ps`, `find` with bounded roots, and `git status/log`. Redact environment values and authorization headers. Do not run broad filesystem or secret searches.

Return a provenance table: observed fact, source surface, timestamp, confidence and unresolved conflict.

## 3. Implement Arc's staged tool-call path

Current defect: `ToolDispatcher.dispatch()` directly invokes handlers. `EthicsGate` is observe-only and the scratchpad is notes, not a code staging layer.

Introduce a state machine:

`PROPOSED → FORECASTED → REFLECTED → AUTHORIZED → EXECUTING → VERIFIED`

Terminal states:

`REVISE | DENIED | FAILED | ROLLED_BACK`

Add a durable `ToolProposal` record containing:

- proposal ID and tool call ID;
- tool name and validated arguments hash;
- purpose and expected useful output;
- affected people/systems/ecosystems;
- dependencies and authorization scope;
- reversibility and rollback plan;
- EthosSymPrev 0–7 forecast plus rationale;
- reflection/revision;
- required approval class;
- execution result hash;
- observed outcome and verification evidence.

Tool metadata must declare capability, side effects, externality, reversibility and approval class. Read-only tools may auto-authorize after validation. Writes, publication, account actions, deletion and irreversible operations require explicit scoped authorization.

Do not let accumulated goodwill offset the independent score of a later action.

## 4. Add a Chromium research layer

Use real Chromium, not a plain HTTP request called a browser.

Required read-only tools:

- `arc_browser_search(query, screenshot=false)`
- `arc_browser_fetch(url, extract_links=true, screenshot=false)`

Requirements:

- Google homepage: `https://www.google.com/`;
- isolated temporary browser profile;
- no inheritance of human cookies, history, extensions or saved passwords;
- HTTP(S) only;
- block credentials embedded in URLs;
- block loopback, private, link-local, reserved, multicast and cloud-metadata destinations unless a separately reviewed local-network mode is enabled;
- bounded timeout, text size and link count;
- readable-text extraction, title, final URL, links, screenshot artifact;
- clearly report consent pages, CAPTCHA and access blocks;
- no form submission, login, publishing, purchasing or executable downloads in the default browser capability;
- place extracted evidence into the request scratchpad with source URL and timestamp.

Prefer a Playwright/Chromium implementation if compatible with Arc's async runtime. Do not call Playwright's synchronous API inside a running asyncio loop. Either make handlers async-aware or isolate browser execution in a worker.

Add tests for URL validation, SSRF blocking, Google query encoding, extraction, timeouts and dispatcher registration.

## 5. Add coherent writing synchronization

Arc needs a composition pipeline, not a larger prompt.

Writing state:

`INTENT → FACT_PACKET → DRAFT → SOURCE_CHECK → REFLECTION → REVISION → FINAL`

The shared fact packet must preserve:

- audience;
- purpose;
- requested action;
- verified facts and citations;
- user-provided facts;
- tone and length;
- sensitive/private fields;
- unresolved uncertainty.

For letters, Arc must not invent names, dates, promises, prices, addresses or authority. The reflection pass checks factual consistency, omitted requests, contradictions, unsupported certainty, tone, repetition and verbosity.

Final output contract:

1. Lead with the answer or finished letter.
2. Include only necessary context.
3. Separate verified facts from assumptions.
4. Do not expose chain-of-thought, scratchpad or tool noise.
5. If blocked, state the exact blocker and the smallest next action.
6. Avoid repetitive summaries and ceremonial filler.

## 6. Documentation

Add a concise Google research guide covering:

- focused questions;
- quoted phrases;
- `site:`, exclusions, `OR`, `filetype:` and `intitle:`;
- opening and verifying primary sources;
- date/version checks;
- scientific population and limitation checks;
- citation preservation;
- boundaries for login, forms, downloads and publishing.

Link it from Arc's existing documentation index without reorganizing the documentation tree.

## 7. Verification and delivery

Run focused tests first, then the existing Arc suite. Add integration tests proving:

- read-only browser calls reach VERIFIED;
- dangerous writes cannot bypass authorization;
- a failed forecast returns REVISE without handler execution;
- outcome verification is recorded;
- scratchpad contents do not leak into final output;
- writing facts remain consistent through revision;
- browser research preserves URLs and citations.

Open a draft PR. Report exact tests, failures, changed files and deployment gaps. Do not merge or deploy without explicit user approval.
