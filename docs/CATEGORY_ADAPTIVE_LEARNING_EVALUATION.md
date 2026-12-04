# Category-Adaptive Learning Loop — Controlled Evaluation

Status: **shadow-only design; not approved for persistent promotion**.

## Verified repository findings

The canonical learning loop remains an external, frozen reference at
`arko-sanyal-loci/LOCI-MEMORY-ENGINE` commit `d344898…`; this repository does
not contain that implementation. Existing Arc components provide pieces, not a
validated adaptive loop: `loci/card_stream.py` performs category retrieval,
`loci/hybrid_compose.py` holds a static category/stream routing matrix,
`loci/cas_router.py` learns model/category affinity, `loci/playground.py` keeps
speculation ephemeral, and `core/speculative_pipeline.py` adapts inference work
by complexity. Synthetic A/B records under `training/arc_dual_inference_ab`
are not live-model proof.

## Experiment contract

Compare A) frozen canonical loop, B) category-adaptive shadow loop, and C) the
same adaptive loop with cross-category bonding disabled. All arms use the same
model, chronological corpus split, seed, active-token budget, latency budget
and visit budget. Raw evidence is immutable; the categorical journal is
append-only; speculation remains ephemeral; only externally verified outcomes
may change shadow ordering; no shadow result may promote persistent heat.

Held-out replay and adversarial fixtures cover same-category recall,
cross-category bridge discovery, contradiction detection, revision after
disconfirmation, source/provenance discrimination, causal-versus-correlational
reasoning, novel categories, and abstention with insufficient evidence.

Each trace logs: prediction → category/stream visits → selected evidence →
candidate conclusion → critique/revision → verified outcome → proposed
rank/heat update. Also log deterministic seed, leakage check and authorization
scope. Unauthorized writes and cross-scope visits must remain zero.

## Metrics and acceptance

Report task correctness; Recall@3; first-correct rank; verified conclusions per
1k active tokens and per second; bridge precision/recall; spurious-bond rate;
contradiction detection/correction; Brier score or ECE; provenance fidelity;
abstention accuracy; category-level negative transfer; visit cost; p50/p95
latency; and unauthorized writes/cross-scope visits. Separate retrieval gains
from reasoning gains by replaying identical retrieved packets across arms.

Acceptance requires no correctness, provenance or security regression; a
meaningful held-out gain within budget; and bounded or lower spurious bonds and
negative transfer, with uncertainty intervals and per-fixture traces. Until
those conditions are met, category adaptation remains shadow-only.
