# Paired endpoint inference harness

`run_endpoint_ab.py` sends each prompt to two OpenAI-compatible `/chat/completions`
endpoints, in seeded randomized order, with the same model identifier, token
limit, temperature, and non-streaming setting. It writes one JSONL record per
prompt pair, including prompt text and hash, endpoint labels/URLs, request order,
actual response text, wall latency, response character count, server-reported
usage tokens, finish reason, timestamp, and the harness Git revision. It does
not score response quality.

The prompt file is JSONL, one object per line:

```json
{"id":"case-1","prompt":"Explain ..."}
```

Example for future local hardware A/B (same model tag must exist on both
servers):

```sh
python training/arc_dual_inference_ab/run_endpoint_ab.py \
  --prompts training/arc_dual_inference_ab/prompts.jsonl \
  --a-base-url http://127.0.0.1:11434/v1 --a-label rtx-only \
  --b-base-url http://127.0.0.1:11435/v1 --b-label dual-gpu \
  --model qwen2.5:14b --max-tokens 512 --temperature 0 \
  --seed 123 --output work/rtx-vs-dual.jsonl
```

Use SSH tunnels to map remote endpoints to distinct local loopback ports. The
runner only permits HTTP on loopback; other destinations require HTTPS.
For an API key, set an environment variable and pass only its variable name with
`--a-api-key-env` or `--b-api-key-env`. Keys are sent as Bearer tokens and are
not written to output. Keep output files private: they include prompt and model
responses. Runs are sequential within each pair; seeded ordering mitigates
consistent A-first/B-first bias, but does not control server load, thermal
state, cache state, or other external factors. Model tag equality does not prove
that server-side weights/quantization are identical; record server configuration
alongside the run. This script was tested with mocks only; no live inference was
run.
