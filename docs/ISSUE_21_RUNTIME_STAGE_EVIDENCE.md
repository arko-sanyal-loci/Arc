# Arc issue #21: scoped runtime stage evidence

This is an isolated additive preview, not the whole release. No production service, repository branch, weights, or hardware changed. [Issue #21](https://github.com/arko-sanyal-loci/arc/issues/21) stays open.

## Revisions reviewed

| Component | Revision | Relationship |
| --- | --- | --- |
| Arc main | b89dd49d766c06f2e5c6fe4fbba4f2bebe0aa0a5 | Common integration base |
| #13 | 0b3cda6be2613d5385fb591e6b2fbfefaa78dcca | LOCI tier starting point |
| #14 | e2c5d73c208c581787d8756b75d2296d57bef748 | Stacked on #13 |
| #20 | 464c13cf0637417799cbdd438996845a6ad7c3dd | Adapter, stacked on #14 |
| #19 | 89ba520e521cb703152404cb5920b6b0be03e83b | Guarded runtime candidate stack |
| #22 | f800079370d485c4b8b5f222b437c3092dc2fcd6 | Private media and work coordination on #19 |
| LOCI | 22cda00781a540acaa3003bbb9076208b4cd7e53 | Pinned canonical source for tests |

PR #23 is separate and not included. The review patch is relative to the locally combined #19/#22 + selected #20 preview (not clean GitHub #22).

## What the preview proves

- The existing authenticated project-memory completion can explicitly select a process-bound staged adapter. It uses an already loaded model/device lease and has no hosted/provider fallback. No new route, environment auto-binding or model download.
- Real ASGI and a synthetic LOCI SQLite fixture verify corrected evidence and provenance, that scope/model denials make no backend call, that unready or nonconfirming devices do not generate, that unexpected provider outputs and backend errors fail closed, and that ordinary provider fallback is not invoked.
- 5 route tests passed; 42 earlier focused tests and four ASGI/Node scenario runners passed again. Adapter lease timeout/cancellation also remains covered by synthetic fixtures. Full pytest, real browser, model generation, GPU, streaming with an attached lease, and live server validation are not demonstrated.

## Matched scoped REST timing

Two runs per path in alternating order. Per run: 10 warmups and 50 timed requests using the same generated data, explicit authorized scope and an immediate mock model response. Includes in-process ASGI, recall and serialization; excludes real network, generation, GPU and cold model loading.

| Path | Median across each run | p95 across each run |
| --- | --- | --- |
| Baseline | 1.462 / 1.462 ms | 2.025 / 2.088 ms |
| Staged adapter | 1.303 / 1.485 ms | 1.846 / 2.119 ms |

The run-to-run variation does not support a speedup claim. Hardware metrics remain unmeasured.

## Issue #21 next gates

1. Confirm real backend attests the exact model digest and physical device plus actual committed/resident resources. An ordinary health response or predicted page-cache/VRAM placement is not that proof. Keep activation off pending this.
2. Add the separate streaming lease contract through final chunk or disconnect and confirmed cleanup. Do not use the historical #20 compatibility expectation of injecting unscoped memory into ordinary REST/WS; retain the no-read policy and test approved scoped retrieval separately.
3. Execute full dependency-equipped suite, independently test both GPU lanes, and pin an integration commit with test/rollback evidence. A reviewed PR can follow. Do not merge or deploy from these results.
