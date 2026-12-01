from core.profile_relevance import RelevanceCandidate, rank_for_profile


def _item(record: str, *, profile: str = "owner", observed: float = 1000,
          restored: float | None = None, semantic: float = 0.7, heat: float = 0.8,
          topics: tuple[str, ...] = ("research",)) -> RelevanceCandidate:
    return RelevanceCandidate("loci-a", record, profile, observed, restored,
                              semantic, heat, topics)


def test_profile_scope_precedes_scoring():
    rows = rank_for_profile([_item("foreign", profile="other", semantic=1),
                             _item("mine", semantic=0.6)],
                            profile_id="owner", interest_weights={"research": 1}, now=1000)
    assert [row.candidate.source_record_id for row in rows] == ["mine"]


def test_original_time_not_restoration_time_controls_decay():
    old = _item("old", observed=1000, restored=10_000)
    fresh = _item("fresh", observed=10_000, restored=1000)
    ranked = rank_for_profile([old, fresh], profile_id="owner",
                              interest_weights={}, now=10_000)
    assert [row.candidate.source_record_id for row in ranked] == ["fresh", "old"]
    assert ranked[0].decayed_heat_component > ranked[1].decayed_heat_component


def test_explicit_interest_changes_rank_without_cross_profile_learning():
    rows = [_item("research", topics=("research",), semantic=0.7),
            _item("music", topics=("music",), semantic=0.7)]
    ranked = rank_for_profile(rows, profile_id="owner",
                              interest_weights={"music": 0.9}, now=1000)
    assert ranked[0].candidate.source_record_id == "music"
    assert ranked[0].interest_component == 0.9


def test_duplicate_source_pair_keeps_one_result():
    rows = rank_for_profile([_item("same"), _item("same")], profile_id="owner",
                            interest_weights={}, now=1000)
    assert len(rows) == 1
