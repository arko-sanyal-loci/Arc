# Limitations and Follow-ups

- Official Hostinger MCP was absent in this environment. No VPS/model identity
  inspection ran; provider, artifact, parameter count, tokenizer, quantization,
  adapters, fallbacks and runtime parity remain unverified.
- Playwright/Chromium is declared but no browser binary was installed here;
  security/extraction behavior was unit-tested with deterministic fakes, not a
  live browser integration run.
- The durable proposal store has a severe measured latency regression. Batch
  state transitions or use a persistent WAL writer, then repeat load tests.
- The writing pipeline is implemented and tested as a component but is not yet
  wired into every chat/completion path.
- Category-adaptive learning, token-budget Pareto comparison, external reference
  arm, LOCI-MSG/IP classification enforcement and model training remain design
  work only. No weights were trained, merged or promoted.
- Repository/Drive/Gmail reconciliation and cross-repository ownership mapping
  require authenticated source access and a separately bounded review.
- Resolve the existing local-profile test fixture without committing private
  profile data.

No deployment, service restart, merge, production mutation or training is part
of this candidate.
