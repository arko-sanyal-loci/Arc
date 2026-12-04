# LOCI memory review for Arc

Source: `arko-sanyal-loci/LOCI-MEMORY-ENGINE` GitHub `main`, reviewed on
2026-11-30. Credit: Arko Sanyal and the contributors listed in that repo's
`AUTHORS.md`; the reused heat and compressor code retains its upstream MIT
license attribution. No private session transcript was copied into this repo.

## Heat structure

| Heat | Current tier | Meaning in Arc | Source |
| --- | --- | --- | --- |
| `H < 0.35` | cold / NVMe | archival | `loci_engine/heat.py` |
| `0.35 ≤ H < 0.70` | mild / RAM | candidate working memory | same |
| `H ≥ 0.70` | hot / VRAM admission | active working set | same and ADR 0001 |

The LOCI ADR reports a 500-trial synthetic sweep: at threshold 0.70, recall
86.9%; at 0.80, 5.6%. We did not reproduce a live-model recall experiment.
Arc's `core/heat.py`, tier routing, cache, calendar, and speculative paths now
share the 0.70 boundary; `tests/test_heat_alignment.py` checks the edge.

## Stream and value traversal

`loci_engine/vectors.py` implements heat-aware hybrid retrieval, and
`loci_engine/value_bus.py` has typed watchers. Arc's `loci/card_stream.py`
partitions I/Q/D/M/S fields and slices by heat, but buffers material before
yielding. LOCI's current source has a research benchmark named stream
traversal; it is not an end-to-end streaming chat or memory API. We found no
TEEL Link implementation or general equilibrium survey in the checked-out
`main` source. Do not equate the existing components with those concepts.

## Session evidence and A/B

Connected memory summaries and Space pages were reviewed for the Arc design.
The large encrypted workstation session archive and complete ChatGPT session
transcripts are not available in this cloud workspace. Session-derived ideas
therefore require source reconciliation before being treated as implemented.

With one Python environment, GitHub `main` LOCI passes 284 tests and skips 9;
the staged ethics branch passes 289 and skips 9. Eight skips require Ollama,
one requires `mcp<2`. The additional five passing cases exercise ethics
argument wiring, share sanitization, and source trust. Neither run tests a
live LLM. Arc's staged branch passes 46 tests plus four subtests, but a model
quality A/B against Arc `main` and a dual GPU A/B still require a working
same-hardware inference endpoint. The paired protocol is in
`docs/ARC_TRAINING_PLAN.md`.
