# Before/After Metrics — Tool, Browser, and Writing Candidate

Measured 2026-11-29 in the same Linux 6.18.57 x86_64 environment with Python
3.12.14 and pytest 9.2.0. Before is frozen commit `8236ced`; After is candidate
commit `88328bd`. Raw values are in `docs/metrics/before_after_metrics.json`
and `.csv`.

| Metric | Before | After | Absolute delta | Relative delta | Class |
|---|---:|---:|---:|---:|---|
| Full-suite tests collected | 5 | 21 | +16 | +320% | MEASURED |
| Full-suite pass | 4 | 20 | +16 | +400% | MEASURED |
| Full-suite fail | 1 | 1 | 0 | 0% | MEASURED |
| New focused governance/browser/writing tests | unavailable | 16/16 pass | unavailable | unavailable | MEASURED after; UNAVAILABLE before |
| Dispatcher 1,000-call success | 1,000 | 1,000 | 0 | 0% | MEASURED |
| Dispatcher 1,000-call mean latency | 1.235 ms | 4,506.201 ms | +4,504.966 ms | +364,810% | MEASURED regression |
| Dispatcher latency standard deviation (5 runs) | 0.213 ms | 1,463.311 ms | +1,463.098 ms | — | MEASURED |
| Category-adaptive quality/token benchmark | unavailable | unavailable | unavailable | unavailable | UNAVAILABLE |
| Active/tool tokens, cache hits, retries, TTFT, cost | unavailable | unavailable | unavailable | unavailable | UNAVAILABLE |

The dispatcher regression is material: durable proposal state currently opens
and commits SQLite work repeatedly for each state transition. It must be batched
or use a persistent WAL connection before production. This candidate should not
be deployed on a high-frequency tool path in its current form.

The one unchanged full-suite failure is
`test_profiles_have_unique_ids_and_https_work_links`: both commits see one
profile in the ignored local profile file while the test expects at least ten.
It is not caused by this candidate.

No valid pre-change implementations exist for the new authorization state
machine, Chromium SSRF controls, evidence synchronization or fact-locked
writing pipeline, so their before values are unavailable rather than zero.
The category-adaptive, quality–token Pareto, Codex reference, model-identity and
36-hour training analyses were not executable from this checkout and are not
represented as measured gains.

## Commands

```text
git worktree add --detach ../arc-before 8236ced
python -m pytest -q                         # in each worktree
python -m pytest -q tests/test_tool_governance.py tests/test_browser_security.py tests/test_writing_pipeline.py
```

The repeated dispatcher fixture called `scratch_read` 200 times per run for
five runs in each worktree, using the same interpreter and host.
