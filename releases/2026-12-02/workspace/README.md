# Arc shadow learning | first offline comparison

Run: `python3 replay.py` and `python3 -m unittest -v`. No network, live
runtime, GPU, repository mutation, memory update or weight training. The exact
previously reviewed admission function is included. The calibration receipts
and reviewer identity are synthetic and created by the fixture; this is not a
live attestation or a claim that a digest proves a source truthful.

The fixture scores route choices (quick, verify, defer), not language-model
answers. It replays four policies with the same pre-cutoff calibration inputs:
frozen quick, exposure-based counts, verified counts within category, and the
same verified counts with manually specified category links for unseen
categories. The 48 test rows are disjoint from the 72 calibration rows, but
are hand-authored variations of 12 scenario templates, not 48 independent
observations. The similar and shifted windows were both built into the fixture
before replay. No test labels enter the fit. This isolation is not validation
on a real human or production corpus.

| Policy | Similar window | Shifted window |
|---|---:|---:|
| Frozen quick | 4/24 | 12/24 |
| Exposure only | 4/24 | 12/24 |
| Verified, within category | 16/24 | 12/24 |
| Verified, with links | 20/24 | 12/24 |

Cross-category links added four correct decisions in the similar window.
They added none in the shifted window and increased the modeled cost by
480 units there (4,320 vs. 3,840; 12.5%). Cost is a fixed fixture proxy,
not measured tokens, latency or money. Every policy answered all eight
shifted cases that the rubric called on it to defer. Keep the candidate in
shadow; don't promote. Next: an independently authored holdout with recent
normal and changed regimes, a measured defer policy for insufficient
evidence, wider seed/source variation, and a comparison on a real frozen
model using equal budgets. Collect only authorized, scoped sources.
