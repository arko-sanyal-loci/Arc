<div align="center">

```
   ╔══════════════════════════════════════════╗
   ║                                          ║
   ║          ▄▄▄    ██████  ██████           ║
   ║         ██ ██   ██  ██  ██               ║
   ║         ██████  ██████  ██████           ║
   ║         ██  ██  ██  ██  ██               ║
   ║         ██  ██  ██  ██  ██████           ║
   ║                                          ║
   ║      Loci-Powered Local AI Runtime       ║
   ╚══════════════════════════════════════════╝
```

**Arc** is a local AI runtime built on the [Loci memory engine](https://github.com/arko-sanyal-loci/LOCI-MEMORY-ENGINE).  
It runs your model locally with persistent memory, dynamic GPU offloading, and a clean chat interface.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square)](https://fastapi.tiangolo.com)
[![License: MIT](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)
[![Billo Tech](https://img.shields.io/badge/Billo%20Tech-arc-6c6cff?style=flat-square)](https://billo.tech)

</div>

---

## What Arc is

See the [changelog](CHANGELOG.md) for version history and the
[runtime adapter guide](docs/INFERENCE_RUNTIME_ADAPTER.md) for staged inference.

Arc is the runtime layer that connects the Loci memory engine to a running language model.  
It gives a local model the same persistent memory, context compression, and failover routing that cloud models take for granted.

```
┌─────────────────────────────────────────────────────────────────┐
│                        Arc Runtime                              │
│                                                                 │
│   Chat UI (port 7860)  ←→  FastAPI + WebSocket                 │
│          │                        │                             │
│          ▼                        ▼                             │
│   Provider Router         Loci Memory Engine                   │
│   LOCAL → NEXOS → XAI     SLP nodes · CAR · CARD · CAS        │
│          │                        │                             │
│          ▼                        ▼                             │
│   ┌──────────────────────────────────────────┐                 │
│   │           Tiered Memory                  │                 │
│   │  HOT  (H≥0.70) → VRAM  48 GB            │                 │
│   │  WARM (H≥0.35) → DDR5  32 GB (XMP1)     │                 │
│   │  COLD (H<0.35) → NVMe  SSD              │                 │
│   └──────────────────────────────────────────┘                 │
│          │                        │                             │
│   Arc B70 (Y=1)           RTX 5060 Ti (Y=0)                   │
│   32 GB GDDR6             16 GB GDDR7                          │
│   608 GB/s internal       448 GB/s internal                    │
│          └────────────────────────┘                             │
│               7.9 GB/s inter-bus (/dev/shm)                    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Hardware target

| Component | Spec | Role |
|---|---|---|
| **Intel Arc Pro B70** | 32 GB GDDR6 ECC · 608 GB/s · 367 INT8 TOPS | Expand lane (Y=1) — target model + speculative draft |
| **RTX 5060 Ti** | 16 GB GDDR7 · 448 GB/s · 759 AI TOPS · Blackwell (sm_120, CUDA 12.8+) | Compact lane (Y=0) — always-warm small models, embeddings, checks |
| **DDR5-5200** | 32 GB · 41.6 GB/s real (XMP1 required) | Warm node buffer |
| **NVMe SSD** | PCIe 4.0+ · ~7 GB/s | Cold node persistence |
| **Inter-bus** | `/dev/shm` · 7.9 GB/s sustained | Cross-GPU channel |

> **XMP1 note**: DDR5 defaults to 4800 MT/s (JEDEC) until XMP1 is enabled.  
> BIOS path: `AI Tweaker → Ai Overclock Tuner → XMP I`  
> Verify: `sudo dmidecode -t memory | grep Speed` — should show `5200 MHz`.

---

## Quick start

```bash
# 1. Clone
git clone https://github.com/arko-sanyal-loci/arc
cd arc

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure
cp .env.example .env
# edit .env — add keys for any cloud provider you intend to use

# 4. Launch
bash start.sh
# → http://localhost:7860
```

Direct Claude is optional. Put an Anthropic API key in a private file (`chmod 600`),
set `ARC_ANTHROPIC_KEY_FILE` to its path in `.env`, and select **Anthropic Claude**
in the chat UI (or send `"provider": "ANTHROPIC"` to `/api/chat`).
`ARC_ANTHROPIC_KEY` is also supported for development. The default is
`claude-sonnet-4-5-20250929`; override it with `ARC_ANTHROPIC_MODEL`. Local remains
the default route, and Claude is never used as an automatic fallback. Direct
Claude tool calls use Arc's bounded REST chat tool loop; WebSocket streaming
returns text only and does not execute tool calls.

Public page text fetch is optional. Set `ARC_BROWSER_FETCH_ENABLED=1` in the
server environment to offer `arc_browser_fetch` to the chat model. It accepts
public HTTPS URLs on port 443, checks DNS and each redirect, verifies TLS,
and returns at most 12,000 characters from a 256 KiB HTML or plain-text page.
It sends no cookies or credentials and does not execute JavaScript. Keep the
flag unset on a private VPS unless outbound public-page access is intended.

Private local documents, pictures, and user-started audio/video capture are
available as a staged module. See [the private media and profile relevance
guide](docs/PROFILE_MEDIA_CLUSTER.md) for setup, consent, storage, and current
limits. Install `requirements-media.txt` for picture previews.

For a workstation checkout and a local Codex handoff driven by a goal,
evidence and learning checkpoints, use [the goal workflow](docs/GOAL_WORKFLOW.md).

---

### Workstation setup (GPU box)

```bash
bash scripts/arc_repair_and_update.sh            # diagnose only, changes nothing
sudo bash scripts/arc_repair_and_update.sh --repair   # fix a broken dpkg state
sudo bash scripts/arc_repair_and_update.sh --update   # drivers, CUDA 12.8+, B70 runtimes, firmware
bash scripts/setup_terminal.sh                   # Starship prompt, fzf, zoxide, `arc` status card
```

The repair script detects WSL2 and then leaves GPU kernel drivers to Windows.
`scripts/install_drivers.sh` is superseded for packages (it pins CUDA 12.4,
which cannot drive Blackwell).

---

## Directory structure

```
arc/
├── core/
│   ├── heartbeat.py        # 140ms tick engine · /dev/shm ring · lane mask
│   ├── engine_sync.py      # Loci ↔ SQLite WAL sync (every 50 ticks)
│   ├── gpu_offload.py      # Dynamic VRAM offload Arc B70 ↔ RTX 5060 Ti
│   ├── tiered_memory.py    # 3-tier placement: VRAM / DDR5 / NVMe by heat
│   ├── context_compression.py # LOCI LDCE: what enters the prompt (kernel/hop/offload)
│   └── api_provision.py    # Provider router: LOCAL → NEXOS → XAI
│
├── app/
│   ├── server.py           # FastAPI + WebSocket server (port 7860)
│   └── static/
│       └── index.html      # Chat UI — dark theme · GPU status · MCP badges
│
├── loci/                   # Loci memory engine (copied from LOCI-MEMORY-ENGINE)
│   ├── slp_encoding.py     # SLP register (20 bytes, L1-aligned)
│   ├── car_front.py        # CAR triage: DROP · SCAR · GOAL · PLAYGROUND · STANDARD
│   ├── card_stream.py      # CARD streaming with budget tiers
│   ├── cas_router.py       # CAS affinity learning (η=0.1 / η=0.3 boost)
│   ├── dual_write.py       # 3-phase dual-write: SQLite WAL + Drive
│   ├── playground.py       # Heat decay and rerun logic
│   ├── overlap.py          # Overlap scalars (w, c, d) — tiebreakers only
│   ├── reconcile_tick.py   # Drift detection (no auto-correction)
│   ├── crystallize.py      # Cross-model agreement (THETA_AGREE=0.65)
│   ├── hybrid_compose.py   # ρ routing matrix
│   └── glassbox_ingest.py  # Gmail → Glassbox Compendium pipeline
│
├── config/
│   ├── arc_config.yaml     # Full runtime config (ring=4 MiB, tiers, keys)
│   └── antigravity.json    # Antigravity 2.0 IDE panels + tasks
│
├── tests/
│   ├── test_tiered_memory.py        # on/offload ledger, decay, hysteresis
│   ├── test_context_compression.py  # LDCE parity with LOCI-MEMORY-ENGINE
│   └── bench_bus_fidelity.py        # SHM ring sizing benchmark
│
├── data/
│   └── bench_bus_fidelity.json  # Benchmark results (4 MiB recommendation)
│
├── requirements.txt
├── start.sh
└── .env.example
```

---

## Memory: two questions, two modules

**What enters the prompt** follows the LOCI engine's LDCE, parity-tested
against `LOCI-MEMORY-ENGINE` (`core/context_compression.py`):

| LDCE tier | Heat | Max items | In the prompt as |
|---|---|---|---|
| **kernel** | H ≥ 0.50 | 7 | full text (stable prefix, KV-cached) |
| **hop** | H ≥ 0.167 | 15 | one-line symbol; full text via `arc_memory_expand` |
| **offload** | below | 50 | nothing; reachable via `arc_memory_search` |

Set `LOCI_DB_PATH` to a LOCI `context2.db` (opened read-only) to turn it on.
Over budget, kernel items degrade to symbols rather than being dropped.

**Where that text is held** is the placement ledger (`core/tiered_memory.py`):

| Tier | Heat | Storage |
|---|---|---|
| **VRAM** | promote at H ≥ 0.80, stay while H ≥ 0.70 | B70 + RTX |
| **DDR5** | 0.35 ≤ H < 0.80 | 32 GB DDR5-5200 |
| **NVMe** | H < 0.35 | SSD |

Heat decays hyperbolically, `h / (1 + t/τ)`, from the heat at last access
(τ by memory class). Kernel items are pinned to VRAM. Migrations are
planned and committed on every heartbeat sync (about 7 s).

### SLP fidelity levels

| Level | Heat | Size | Tier |
|---|---|---|---|
| `α_floor` | 0.05 | 32 B | NVMe |
| `low` | 0.15 | 76 B | NVMe |
| `warm` | 0.35 | 268 B | DDR5 |
| `active` | 0.55 | 2 KB | DDR5 |
| `hot` | 0.70 | 8 KB | VRAM |
| `burning` | 0.85 | 16 KB | VRAM |
| `sovereign` | 0.9999 | 32 KB | VRAM (pinned) |

---

## Provider routing

> Planned: local-first hybrid engine with paid remote oversight. See
> [docs/HYBRID_INFERENCE_DESIGN.md](docs/HYBRID_INFERENCE_DESIGN.md).

Arc routes completions through a priority chain:

```
LOCAL (Ollama / llama.cpp)
  ↓  if unreachable
nexos.ai  (compute offset — 200+ models, OpenAI-compatible)
  ↓  if unreachable
xAI Grok  (failsafe)
```

Health is polled every 30 seconds. Routing switches automatically.

---

## MCP compatibility

Arc exposes an MCP server at `POST /mcp`. Tools available to any MCP client:

| Tool | Description |
|---|---|
| `arc_chat` | Single-turn or streaming chat |
| `arc_memory_search` | Search Loci SQLite nodes by content |
| `arc_memory_expand` | Full text of a LOCI memory item shown as a symbol |
| `arc_status` | Heartbeat tick, GPU utilisation, provider health |

Antigravity 2.0 IDE connects automatically via `config/antigravity.json`.

---

## Bus sizing

The code uses `/dev/shm` for host-local shared memory. It does not provide
transport between separate machines. The `7.9 GB/s` value below is a configured
assumption, not a measured GPU-to-GPU or network result. The sizing script
generates synthetic packets and measures CPU-side encoding; it does not measure
the shared-memory bus or inference traffic.

| Ring size | Tick buffer | Drain time |
|---|---|---|
| 4 MiB (configured minimum) | derived from synthetic traffic assumptions | estimated using configured 7.9 GB/s |

Sizing script: `python tests/bench_bus_fidelity.py`. For current router and
director gaps, see [`docs/INFERENCE_DIRECTOR_MAP.md`](docs/INFERENCE_DIRECTOR_MAP.md).

---

## Part of the Loci ecosystem

```
Glassbox Compendium  ←─────────────────────────────┐
(universal knowledge)                               │
       │                                            │
       ▼                                            │
Loci Memory Engine   ←── Arc Runtime  ←── Chat UI  │
(SLP · CAR · CARD)        (this repo)              │
       │                       │                    │
       ▼                       ▼                    │
  SQLite WAL             GPU Offload ───────────────┘
  Google Drive           Tiered Memory
```

[LOCI-MEMORY-ENGINE](https://github.com/arko-sanyal-loci/LOCI-MEMORY-ENGINE) ·
[LOCI-Coordinate-BUS](https://github.com/arko-sanyal-loci/LOCI-Coordinate-BUS) ·
[LOCI-Card](https://github.com/arko-sanyal-loci/LOCI-Card)

---

## License

MIT © [Billo Tech](https://billo.tech) · Built by [Arko Sanyal](https://github.com/arko-sanyal-loci)

## Offline command-center ledger

Arc's local command center exposes an append-only SQLite activity and evidence ledger at `data/arc_offline_cache.sqlite` (override with `ARC_OFFLINE_CACHE_DB`). It needs no network connection. Inference events retain metadata and a SHA-256 fingerprint of the request text, not prompt or response bodies. Liability records are locally entered claims with a source note or evidence reference; they are not legal determinations and have no upstream Gmail/accounting synchronization. The dashboard refreshes every five seconds while open. Keep the app bound to loopback for local-only operation.

Agents can use `POST /api/agent/chat` from loopback with a bearer token. Set `ARC_AGENT_CREDENTIALS_FILE` on the server to a private 0600 JSON file containing a map of agent IDs to a 32+ character random `token`, authorized `projects` and Locus IDs, and optional `providers` (defaults to `LOCAL`). For development, `ARC_AGENT_CREDENTIALS_JSON` is a fallback when no file is set:

```json
{"agent-a":{"token":"<32+ random characters>","projects":{"project-a":["locus-1"]},"providers":["LOCAL"]}}
```

The request supplies `agent_id`, `project_id`, `locus_id`, `task_id`, `messages`, and optional `model`, `provider`, and `max_tokens`. The server verifies the token against the claimed agent and its allowed project, Locus, and provider before constructing `AgentCacheScope`. Tools, streaming, and caller-selected temperature are unavailable on this route. Requests outside loopback are rejected. The general `/api/chat` and `/ws/chat` routes never set an agent cache identity.

Trusted in-process agent callers may also set `CompletionRequest.agent_cache_scope` directly. Cache keys include the exact oriented provider payload, provider, account credential, and scope. Only successful tool-free, non-streaming requests with `temperature=0` are stored; prompts and credentials are held only long enough to compute a keyed fingerprint. Response bodies are bounded to 64 entries, 2 MB, and 60 seconds in process memory.

For encrypted offline redundancy, set `ARC_AGENT_RESPONSE_CACHE_DIR` to a private local directory before starting Arc (for example, `data/agent-response-cache`). This optional mode requires `cryptography`. It creates a 0700 directory and a 0600 Fernet key file, then writes only encrypted, authenticated response entries by atomic replacement. Entries have the same bounds and expiry as RAM entries; the key enables exact cache reuse after a restart. Keep the key file private and backed up separately if recovery matters. No response is written to the offline ledger. The continuously refreshed orientation timestamp means ordinary repeated calls will usually miss; a trusted agent integration needs an explicit stable-context policy before response reuse can be effective. VPS sync still requires an authenticated private transport and is not implemented.

Profiles and the SQLite cache are stored under ignored `data/` paths. `config/member_profiles.example.json` is a generic template; user-specific profile data is not part of the repository.

The synthetic A/B scaffold and provenance notes are under `training/arc_dual_inference_ab/`. It does not change weights or claim real inference speedup.
