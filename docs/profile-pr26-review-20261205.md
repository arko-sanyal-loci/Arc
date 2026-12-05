# Profile input boundary and PR24/26 consolidation — 5 December 2026

## Source history preserved

[PR24](https://github.com/arko-sanyal-loci/Arc/pull/24) head
`1a09ba3c4fa9250b7c6810b1e14a3ba541df825a` is the direct ancestor of
[PR26](https://github.com/arko-sanyal-loci/Arc/pull/26) head
`041ffc9059f6727b098a9e9291f024907d231f0f`. GitHub compare reports ahead1,
behind0 and merge-base equal to PR24's head. All34 changed file blobs from PR24
are identical in PR26. The sole additional commit changes six files: engine
sync, profile ranking, telemetry retention, their reliability tests and review.

PR24 is closed as superseded by PR26, not merged into main. Both original
branches/commits remain preserved; PR26 is the single review entry for that staged
runtime work. No PR26 pull-request workflow run was returned by the bounded check;
this is not proof no historical/manual validation exists. Closure is based on
exact source containment, not a production-readiness claim.

Against canonical Arc0f8d8cae, PR26's64 proposed files contain25 identical blobs
and39 different/absent blobs; PR24's34 contain2 identical and32 different/absent.
Missing paths do not prove the same capability is absent everywhere. The broad
project/runtime/UI patch must not replace current login/media guards or scoped
canonical interfaces wholesale.

Six narrow snapshots were read without importing/executing the recovered module:

| Path | Exact proposed Git blob |
| --- | --- |
| core/profile_relevance.py | 6efd56463036cdee67a04db64a9fc299aa38aa16 |
| core/sync_retention.py | cc0fc53f50031fc2b315b9f10139ac3ffcfd8200 |
| core/engine_sync.py | 4f22b4848824575a821d832cc841099f5b99d4e1 |
| tests/test_engine_sync_retention.py | 8f372932a5d27eaea52e39c70df0724f45446926 |
| tests/test_reliability.py | d03fb23d8769b8425ca6a39b29eef681778bc26b |
| docs/ARC_RELIABILITY_REVIEW_2026-12-01.md | 8e4aa0107c35906ceeb05d5fbcace92aa369775d |

## Narrow canonical correction

The current pure profile ranker accepted True as semantic similarity; a
synthetic baseline returned score0.7100000000000001. Fractional limit1.5 failed
later with TypeError, and a 10**1000 semantic value raised OverflowError. These
are numeric-input boundary defects, not observed private-data leaks.

The canonical helper now requires exact int/float values excluding bool,
normalizes representable finite values and returns ValueError for invalid or
unrepresentable inputs. It validates now, decay, unit semantic/heat/interest
values and original observation time; limit must be an exact integer1..100.
Overflow in elapsed time is rejected before decay. Candidate scope exclusion
still occurs before candidate numeric validation. Normal weights, time decay,
ordering, original-vs-restored timing and first-seen deduplication are unchanged.

This library remains an unwired ranking utility. A matching profile label is not
identity or consent; callers must authorize current user/workspace/partition and
filter source records before ranking. Numeric validity is not factual validity,
calibrated confidence or permission to use a memory.

## Deliberately unported work

PR26's deterministic best-scoring duplicate avoids first-seen order dependence
and does not sum repeated scores. But selecting the highest score among the same
source key can prefer an old observation: resolve canonical current revisions,
conflicts and authorization first. Do not supersede facts by relevance. This
source stage leaves existing duplicate selection unchanged rather than silently
adopting a different conflict-resolution policy.

Telemetry retention deletes only engine_syncs, not memory/provenance ledgers,
and is proposed as opt-in inside the write transaction. ID-gap pruning can retain
fewer than the row ceiling. A caller passing telemetry_retention="false" is still
truthy in the proposed code. Explicit bool/None validation, a verified backup,
disposable-telemetry classification and an authorized activation are prerequisites.
No retention code, engine schema, SQL deletion, live service or environment flag
was ported or activated. User memories and provenance are not this telemetry.

Independent source review confirmed the numeric correction and these boundaries.
Validation:114 full-runtime unittest cases pass;86 profile/OIDC/scoped-note cases
and85 numeric subtests pass. The latter includes the72 unchanged scoped/login
cases plus4 existing profile cases and10 new numeric cases (those ten are also
in the unittest run; counts are not additive). Independent focused profile checks
pass14 cases/85subtests; lint/diff checks pass. All fixtures are synthetic. No real memory,
vector, cache, queue, private export, GPU/model call or production migration was
performed. Existing identity/consent/runtime/quality gates and all unmerged novel
source remain retained.
