"""CPU-only profile numeric contracts; scoring neither authorizes nor chooses revisions."""
from dataclasses import replace
import unittest

from core.heat import ALPHA_FLOOR
from core.profile_relevance import RelevanceCandidate, rank_for_profile


HUGE = 10**10000
BAD_NUMBERS = [('true', True), ('false', False), ('nan', float('nan')),
               ('positive-infinity', float('inf')), ('negative-infinity', -float('inf')),
               ('string', '0.5'), ('none', None), ('huge-int', HUGE)]


def candidate(**changes):
    return replace(RelevanceCandidate('synthetic-db', 'synthetic-record', 'owner',
                                      1000, None, .6, .8, ('research',)), **changes)


def rank(items=None, **changes):
    arguments = {'profile_id': 'owner', 'interest_weights': {'research': .4},
                 'now': 1000, 'tau_days': 20, 'limit': 10}
    arguments.update(changes)
    return rank_for_profile([candidate()] if items is None else items, **arguments)


class ProfileNumericBoundaryTests(unittest.TestCase):
    def test_candidate_semantic_heat_and_observation_require_finite_nonbool_numbers(self):
        for field in ('semantic_similarity', 'heat_at_observation', 'original_observed_at'):
            for label, value in BAD_NUMBERS:
                with self.subTest(field=field, invalid=label), self.assertRaises(ValueError):
                    rank([candidate(**{field: value})])

    def test_global_now_tau_and_interests_require_finite_nonbool_numbers(self):
        for label, value in BAD_NUMBERS:
            for field in ('now', 'tau_days'):
                with self.subTest(field=field, invalid=label), self.assertRaises(ValueError):
                    rank(**{field: value})
            with self.subTest(field='interest', invalid=label), self.assertRaises(ValueError):
                rank(interest_weights={'research': value})

    def test_unit_values_and_tau_range_rejected_as_value_errors(self):
        for value in (-1, -0.000001, 1.000001, 2):
            for field in ('semantic_similarity', 'heat_at_observation'):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    rank([candidate(**{field: value})])
            with self.subTest(field='interest', value=value), self.assertRaises(ValueError):
                rank(interest_weights={'research': value})
        for tau in (0, -1, 3650.00001, 3651):
            with self.subTest(tau=tau), self.assertRaises(ValueError):
                rank(tau_days=tau)

    def test_limit_requires_bounded_exact_integer_not_fractional_or_bool(self):
        invalid = BAD_NUMBERS + [('fractional', 1.5), ('integer-float', 1.0),
                                 ('zero', 0), ('negative', -1), ('above-max', 101)]
        for label, value in invalid:
            with self.subTest(limit=label), self.assertRaises(ValueError):
                rank(limit=value)
        self.assertEqual(len(rank(limit=1)), 1)
        self.assertEqual(len(rank(limit=100)), 1)

    def test_finite_timestamp_subtraction_overflow_is_rejected_not_silently_decayed(self):
        with self.assertRaises(ValueError):
            rank([candidate(original_observed_at=-1e308)], now=1e308)

    def test_real_zero_and_unit_endpoints_keep_existing_heat_floor(self):
        low = rank([candidate(original_observed_at=0, semantic_similarity=0,
                              heat_at_observation=0)],
                   now=0, interest_weights={'research': 0}, tau_days=1)[0]
        self.assertEqual(low.semantic_component, 0)
        self.assertEqual(low.interest_component, 0)
        self.assertEqual(low.decayed_heat_component, ALPHA_FLOOR)
        self.assertEqual(low.score, .20 * ALPHA_FLOOR)
        high = rank([candidate(original_observed_at=0, semantic_similarity=1,
                               heat_at_observation=1)],
                    now=0, interest_weights={'research': 1}, tau_days=3650)[0]
        self.assertEqual(high.semantic_component, 1)
        self.assertEqual(high.interest_component, 1)
        self.assertEqual(high.decayed_heat_component, 1)
        self.assertEqual(high.score, 1)

    def test_mixed_integer_float_values_reproduce_transparent_original_formula(self):
        item = candidate(original_observed_at=0, semantic_similarity=.6, heat_at_observation=.8)
        row = rank([item], now=86400.0, interest_weights={'research': .4}, tau_days=10)[0]
        expected_heat = .8 / (1 + 86400 / (10 * 86400))
        self.assertAlmostEqual(row.decayed_heat_component, expected_heat)
        self.assertAlmostEqual(row.score, .55 * .6 + .25 * .4 + .20 * expected_heat)
        ints = rank([candidate(original_observed_at=1000, semantic_similarity=1,
                                heat_at_observation=1)],
                    now=1000.0, interest_weights={'research': 1}, tau_days=20.0)[0]
        floats = rank([candidate(original_observed_at=1000.0, semantic_similarity=1.0,
                                  heat_at_observation=1.0)],
                      now=1000, interest_weights={'research': 1.0}, tau_days=20)[0]
        self.assertEqual(ints.score, floats.score)
        self.assertEqual(ints.decayed_heat_component, floats.decayed_heat_component)

    def test_future_grace_boundary_preserves_existing_behavior(self):
        row = rank([candidate(original_observed_at=1300)], now=1000)[0]
        self.assertEqual(row.decayed_heat_component, .8)
        with self.assertRaises(ValueError):
            rank([candidate(original_observed_at=1300.001)], now=1000)

    def test_foreign_profile_invalid_numbers_are_skipped_before_scoring_or_dedup(self):
        own = candidate()
        expected = rank([own])
        for label, invalid in BAD_NUMBERS:
            foreign = candidate(profile_id='other', semantic_similarity=invalid,
                                heat_at_observation=invalid, original_observed_at=invalid)
            # Sharing source IDs cannot let a rejected foreign item mark own source seen.
            with self.subTest(invalid=label):
                actual = rank([foreign, own])
                self.assertEqual(actual, expected)
                self.assertEqual(rank([foreign]), [])

    def test_first_seen_duplicate_semantics_are_unchanged_not_best_score_selection(self):
        first = candidate(semantic_similarity=.1, heat_at_observation=.1)
        later = candidate(semantic_similarity=1, heat_at_observation=1)
        actual = rank([first, later])
        self.assertEqual(len(actual), 1)
        self.assertIs(actual[0].candidate, first)
        self.assertEqual(actual, rank([first]))


if __name__ == '__main__':
    unittest.main()
