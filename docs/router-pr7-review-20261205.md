# PR7 routing boundary review — 5 December 2026

Decision: preserve [Arc PR7](https://github.com/arko-sanyal-loci/Arc/pull/7)
head `14f658afcff86df639500c14338124c4be79fcdd` as unmerged research. Do not
copy it into the private dispatcher. Native transport, explicit token/context
options and observed latency/error trends are useful concepts, but the proposed
selection, memory and spending boundaries do not meet the current rollout gates.
This is not evidence that PR7 is deployed or that private disclosure occurred.

## Exact source and reproducible probes

Reviewed `core/gradient_router.py`, Git blob
`90e4c84a1b50271651604129dc7cc53309ef6196`, 26,493 UTF-8 bytes, SHA-256
`03ceb82b36d759ffb74cf7f288a2e4c5b90b78d4f0dda97e74344a2c2a036e78`;
its proposed tests, blob `6e184b93fb31f84b33cf7d4b442e3826d722cf01`, 11,563 bytes,
SHA-256 `5db182729cb3e3e43ae44ee52e8755e75ba4d601f22a382329b1c933194599e3`.
Both byte counts and Git object hashes were checked. The capture helper initially
added one extra trailing newline; original captures were preserved separately,
and only exact verified source is accepted by the probe.

From the Arc checkout, provide that separately retrieved source:

```bash
python research/router_review/probe_pr7.py /path/to/pr7/core/gradient_router.py
```

The probe refuses any other source hash. It compiles only selected reviewed pure
classes/methods, with synthetic providers, fixed time, fake health and model names.
It never imports the full recovered module, constructs a real provisioner,
starts an application, reads memory stores or makes hardware/provider requests.
This selective execution is not an arbitrary-code sandbox. Results are retained
in `research/router_review/pr7-negative-probes-20261205.json`.

| Boundary | Reproduced result |
| --- | --- |
| Two equal initial remote scores | TypeError: tuple max compares non-orderable Provider enums before the intended tie rule |
| Unknown local VRAM from corrected monitor | TypeError: None multiplied by the VRAM penalty |
| No remaining cloud budget | No-candidate path invokes a fallback that can select NEXOS without rechecking cap |
| LOCAL preference / higher XAI score | XAI selected; the parameter named force_provider is not a restriction |
| Requested qwen:7b, disk list qwen2:99b | is_loaded returns true from prefix matching |
| Equally successful transport, different speed | Scores converge to 0.600000 vs0.119979; answer correctness is not an input |
| Streaming accounting call inventory | No _record/spend call in stream_route; no stream/provider was run |

The fallback probe uses an explicit fake provisioner selecting NEXOS: it proves
the router delegates beyond its cap filter, not that every preferred provider
falls back to cloud. Current canonical APIProvisioner keeps LOCAL local, while
LOCAL_INTEL/LOCAL_SGLANG have cloud fallback paths. The router itself can select
cloud before that stage. Proposed tests stub numeric GPU pressure and do not
cover unknown telemetry; their cap test only checks fallback was invoked.

## Additional source findings

- `_apply_loci_compression` reads ambient LOCI_DB_PATH and prepends memory before
  choosing a provider. It has no verified issuer/sub, workspace or current consent
  argument. It adds a context block; it does not itself compress the supplied
  conversation. There is no demonstrated token saving, fidelity or KV-cache gain.
- `_pick_by_gradient` considers every healthy provider. With the canonical enum,
  explicit-only ANTHROPIC can enter implicit ranking and is outside the two-provider
  budget checks. This is a compatibility hazard, not an observed remote call.
- Budget checks reserve nothing, count estimated output only, and record after
  completion. Input tokens, concurrent admission and streaming are not bounded.
  Actual provisioner fallback may differ from the provider charged by `_record`.
  Restoring a budget snapshot also replaces the configured cap. Shared /dev/shm
  paths lack tenant/workspace separation and do not provide reboot durability.
- Native options are merged after num_predict, so supplied options can override
  its output limit. There is no exact manifest/context/device/full-residency or
  terminal-response check. is_loaded queries /api/tags (disk inventory), not
  /api/ps residency, and dispatch does not call it anyway. Keep-alive sends a
  generation request; it is not proof of pinning or an idle metadata operation.
- Native streaming does not check HTTP success or require a completed terminal
  receipt and skips malformed JSON. Streaming records neither throughput/error
  observations nor spend. Cancellation/uncertain completion has no durable fence.
- Native score tokens mean output; canonical compatibility responses can report
  total input+output. These are incomparable throughput numerators. Native latency
  is captured before JSON body reading, not a fully defined end-to-end interval.
  EMA uses transport failure, not factual accuracy or representative task quality.

## Coherent integration order

Use the existing engine `tools/loci-local-deployment/scripts/route_policy.py`
and `dispatch_checks.py` at engine `e96ce4540587264ae8214404825c345c7dfe3472` as
planning/validation foundations; do not introduce another database or parallel
private router. Those libraries are not a complete live dispatcher either.

1. Authorize the verified principal, workspace, work/personal partition and
   current revocable purpose/provider consent. Recall only through canonical
   TenantAccess and current citations. Administrative schema access never grants
   another person's memory content. An embedding match never supplies identity.
2. Filter exact model/digest and physical lane by demonstrated task/complexity
   quality, complete input/output budget, privacy and fresh resource evidence.
   Unknown measurements deny admission. Keep 16/32GiB lanes separate.
3. Reserve authorized resources and spending atomically before dispatch; no
   implicit cloud fallback, downloads or retry. Preserve uncertain work until
   independently reconciled. Scope queues/caches/vectors/exports as well as notes.
4. Rank only already eligible profiles using comparable measured latency and
   output-token throughput. Retain raw samples, task/model/context/hardware
   revisions and calibration. An EMA is an observation trend, not evidence of
   reasoning quality, factual confidence, user reliability or personal judgment.
5. Enforce native options/terminal receipts and reconcile actual provider usage,
   streaming cancellation and errors. Recheck identity, consent and current
   memory revisions at disclosure. New transports must preserve all guards.
6. Admit compression only after a fresh representative paired quality study.
   PR32's 64-case, 128-generation study failed the retained loss gate; post-hoc
   source-coverage diagnostics are not held-out model accuracy. Do not rerun a
   frozen study, change golds, or activate compression from this source review.

Keep heat (relevance/staging), calibrated outcome confidence, performance and
policy eligibility as separate quantities. Speed can optimize an admitted plan;
it cannot erase serious-harm review, current consent or an unmet quality gate.
No runtime code, services, private data, models or production profiles were
activated by this review. Independent source review corroborated these findings.
