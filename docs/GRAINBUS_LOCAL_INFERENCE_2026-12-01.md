# Arc — independent VPS inference and GrainBus review (2026-12-01)

Additive review candidate on main b89dd49d766c06f2e5c6fe4fbba4f2bebe0aa0a5. Canonical LOCI coordination bus reviewed at 22cda00781a540acaa3003bbb9076208b4cd7e53. No production routing or service changed.

## Root cause and scope

GPU offload source can substitute assumed VRAM availability; speculative draft/verify methods are simulated; the existing inference director does not establish parallel inference. /dev/shm is host-local. Actual VPS remote tensor traffic, network throughput and GPU residency remain unverified. Remote job-level HTTP inference is different from transmitting intermediate tensors or KV cache.

## Operator pilot

On the verified VPS, run `python3 scripts/ollama_local_preflight.py`. This is read-only. The standard systemd Ollama service must own its private IPv4 loopback listener, not a forwarding process or public bind. If process ownership is hidden, use the authorized local operator. Review actual RAM/cgroup headroom and the existing model-store path. Reserve a maintenance window or dedicated instance; idle snapshots cannot provide exclusive leases.

If the exact Qwen3 1.7B Q4_K_M pilot is missing and host RAM/cgroup and storage checks permit, run `python3 scripts/ollama_local_preflight.py --pull --model-store /actual/verified/model-store` with the actual path. Then run `python3 scripts/ollama_local_preflight.py --smoke`. The smoke uses synthetic arithmetic, requests num_gpu=0, context 2048 and 32 output tokens; checks actual model/digest and reported zero VRAM; reports generation counters. No live results have been collected. Review and pin the installed digest before promotion. Socket timeout is not proof of cancellation. No services restarted or other weights unloaded. The 4 GiB available host RAM and 5 GiB free model-store checks are initial conservative admission policies, not sufficient for all cgroup/concurrency configurations.

## Existing bus integration

The reference publisher targets the existing SecureEventBus.publish interface. Host-bound sender/project/peer scope; signed packet content contains only SHA-256 task, result and evidence references. Receiver must verify signature, freshness, scope, recipient and lease, and resolve content only from approved artifact storage. Hashes do not grant authorization or establish correctness. No real transport or receiver integrated. No raw prompts, tensors, weights or KV cache in coordination packets.

A per-direction governor budgets application payload bytes (not wire bytes). Initial data cap 64 KiB/s; half the observed delivery rate, max 10% increase per sample, immediate decreases; 1 KiB/s reserved control; 8 KiB data burst and 1 KiB control burst. Missing or stale (15 seconds) ACK samples pause data. Trusted transport must correlate/deduplicate ACKs and use an authorized bounded bootstrap probe. No wire shaper, ACK collector, background queue or live failover is implemented.

## Validation

14 isolated unittest checks passed; py_compile passed. Tests use fixtures for bus and process inspection, not real inference/transport. Run `python3 -m unittest discover -s tests -p test_grainbus_inference.py -v` on the pinned checkout. Production blockers: verify host/port ownership, model capacity/digest, CPU smoke, measured traffic and live transport, full regression; reconcile PR #25 dispatch, #27 model routing and #24/#26 runtime/reliability. Keep model and KV cache on execution node; standby receives approved checkpoints. No automatic merge/deploy, organization transfer or credential changes.

Ollama references: https://docs.ollama.com/api/chat ; https://docs.ollama.com/api/ps ; https://docs.ollama.com/api/tags .
