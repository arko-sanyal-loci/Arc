# Arc GPT: staged training and measurement plan

## Current evidence

Arc currently routes requests to model endpoints; no trained Arc weight file is
committed or verified. `core/lora_kd_trainer.py` has simulated logits and no
optimizer update. `training/arc_dual_inference_ab/` measures a synthetic
scheduler, not live model quality, GPU throughput, or learned weights. The
7.9 GB/s inter-bus figure is an assumption in a synthetic sizing script.
Keep these results labeled as scaffolds.

## Stage 1: inventory and a private inference baseline

On the **Hostinger VPS**, record OS, CPU, RAM, disk, and GPU, then select a
chat model that fits. `nomic-embed-text` provides embeddings and must not be
used as the chat model. Run Ollama or another OpenAI-compatible local server on
loopback, install one small chat model and Nomic separately, and make one real
inference request. Keep Arc and the Control Center private through SSH tunnel
access. Capture package/model revisions and checksums in the release manifest.

On the **Ubuntu workstation**, first confirm a normal desktop boot and detect
the reported RTX 5060 Ti and Intel Arc Pro B70 independently. Record driver,
firmware, CUDA and Level Zero versions. Existing installer scripts target
different Ubuntu releases and contain `curl | sh` steps; review them against
the installed OS before using them. Do not infer that 16 GB and 32 GB VRAM
form one addressable 48 GB pool.

## Stage 2: measure the GitHub baseline against staged Arc

Compare GitHub `main` with the staged branch using the **same** model, host,
prompt set, context, sampling settings, seed where supported, and request
order randomized by pair. Include factual recall, coding with fenced code
blocks, long context with exact IDs, scratchpad/tool traces, safe browser
requests, and refused/unauthorized actions. Include negative tests for secret
leakage, prompt injection, and stale cache entries.

Record each request's actual provider input/output tokens, latency to first
token, total latency, output quality from a blind rubric, tool success,
compression ratio, cache hit, and CPU/GPU/RAM/disk readings. Calculate paired
differences with confidence intervals. Record provider pricing at test time
before computing cost savings. The TF-IDF source's 8.89x and 39% figures are
reported historical claims; do not reuse them as measured Arc results.

The current code can run deterministic compression and HTTP tests in CI. A
full model A/B waits for the actual model endpoint and same-hardware baseline.

## Stage 3: two independent GPU lanes

Run one validated model endpoint on RTX and one on Intel Arc. First measure
each lane alone. Then dispatch a fixed request set to both in parallel with
bounded concurrency and a director that selects or synthesizes with source
citations and uncertainty. Compare RTX-only vs dual-lane paired cases. Measure
tail latency, tokens/s, VRAM, GPU utilization, transfer bytes, and response
quality. The current `app.arc_chat` BOTH path is sequential fallback; current
`core/speculative_pipeline.py` uses placeholder draft tokens. Neither proves
parallel inference or cross-vendor token offload.

## Stage 4: train only after the baseline is stable

Define the intended Arc base model, license, dataset provenance, consent,
holdout split, target behaviors, and training budget. Build a real LoRA/QLoRA
pipeline with forward/backward/optimizer steps and saved adapter checkpoints.
Do not train on benchmark holdouts or private session archives by default.
Compare the adapted model against the same unadapted base on the held-out
rubric. Keep the upstream base, adapter, tokenizer, config, and hashes so the
result is reproducible and reversible.

## Runtime modules and acceptance gates

| Module | Gate before calling it working |
| --- | --- |
| Claude | Direct or gateway key stored outside Git; live authenticated request and usage accounting. |
| Chat | REST and streaming request tested against the installed model. |
| Scratchpad | Request-local isolation and model/tool use in one bounded turn. |
| Tools/MCP | Schema validation, allowlisted capabilities, explicit write authorization, capped calls, and result reinjection. |
| Browser | Fetch policy, SSRF protection, untrusted-page handling, and source citation. |
| Image generation | Separate selected image model/provider, rights and resource checks, output artifact test. |
| Code blocks | Render fenced code safely; do not execute code without an explicit tool permission. |
| OS awareness | Local host snapshot only, clearly labeled by device and fresh timestamp. |
| Provenance | New work-chain verification, external head anchor, credits, and rollback log. |

The owner prefers Claude for reasoning and clear direct English from Arc.
Treat this as a product preference; it is not evidence that Arc weights have
already learned Claude-like behavior.
