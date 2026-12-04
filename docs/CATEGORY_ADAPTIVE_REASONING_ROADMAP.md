# Category Adaptation, Critical Reasoning, and Weight Training

Category-adaptive learning can reduce some forms of parroting by improving
which evidence Arc retrieves, when it crosses category boundaries, when it
schedules critique, and how verified outcomes change future routing. It cannot
by itself guarantee critical or deductive reasoning, and it does not alter
model weights. Retrieval/routing adaptation and weight training are separate
systems with separate evidence and authorization boundaries.

This change does **not** train or mutate weights. Continuous self-training from
Arc's own unverified output is explicitly out of scope: it creates self-echo
and model-collapse risk, confirmation bias, reward hacking, catastrophic
forgetting, provenance contamination, and cross-category negative transfer.

## Gated research path

1. Build the adversarial reasoning benchmark and independent verifier first.
2. Capture provenance-linked successful and failed traces without promotion.
3. Curate, deduplicate and decontaminate candidate training pairs; retain raw
   immutable evidence and record exclusions.
4. Run an offline LoRA/adapter experiment against a frozen base model. The
   base weights and canonical retrieval arm remain unchanged.
5. Evaluate the adapter and frozen model on held-out chronological and
   out-of-distribution cases, separating retrieval gains from reasoning gains.
6. Require correctness, provenance, safety, category-regression and
   calibration gates, with uncertainty and per-fixture traces.
7. Obtain explicit human approval for a signed, versioned artifact with a
   tested one-click rollback before any deployment is considered.

Use copy-on-train champion–challenger operation: freeze the active serving
model (champion), then snapshot the exact base model, tokenizer, configuration
and corpus manifest. Train only a candidate copy—preferably a versioned
LoRA/adapter—as a background challenger. Compare champion and challenger on
identical held-out, adversarial, category-transfer, provenance, calibration,
latency and regression suites. Promotion requires measured gains with no
safety or governance regression, atomic activation, retention of the prior
champion, and instant rollback.

Do not average or merge arbitrary independently trained full-model weights. If
an adapter is ever merged into a base checkpoint, preserve both the adapter and
the pre-merge base, record hashes, configuration and data lineage, then rerun
post-merge parity tests because merged inference may differ. This handoff
authorizes design and tests only—no training, weight mutation or promotion.

If any gate fails, keep the work offline/shadow-only. Heat remains an ordering
signal, not truth; only verified external outcomes may influence later routing
or a future curated training set.

## Research anchors (not Arc reproduction evidence)

These primary works motivate challenger experiments but do not establish that
their gains transfer to Arc's models or corpus:

- [Cao et al., NAACL 2021](https://aclanthology.org/2021.naacl-main.310/):
  dynamic knowledge distillation and output-bias correction for continual NMT.
- [Man et al., Findings EMNLP 2024](https://aclanthology.org/2024.findings-emnlp.455/):
  iterative continual multi-domain NMT with pluggable modules and transfer.
- [Liang et al., ACL 2024](https://aclanthology.org/2024.acl-long.588/):
  semi-supervised contrastive distillation for incremental NMT.
- [Carrión and Casacuberta, 2025 preprint](https://arxiv.org/abs/2512.09910):
  LoRA continual NMT, calibrated adapter combinations and gradient-history
  regularization. Treat as preprint evidence until independently reproduced.
- [Abbes et al., PMLR 330](https://proceedings.mlr.press/v330/abbes26a.html):
  replay and gradient alignment for continual multilingual pretraining.

The practical candidate to test is a frozen base with domain/category LoRA
challengers, balanced replay, and distillation or regularization, selected or
composed dynamically. This is a research hypothesis—not authorization to train,
live-merge full weights, or deploy.
