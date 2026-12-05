"""Synthetic native-chat counters only; no transport, models, devices or admission."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict
import math
import unittest

from core.ollama_metrics import MetricsUnavailable, NativeChatMetrics, native_chat_metrics

MODEL = 'synthetic-model:7b'


def terminal(**changes):
    return {'model': MODEL, 'done': True, 'done_reason': 'stop',
            'prompt_eval_count': 25, 'eval_count': 100,
            'eval_duration': 1_000_000_000, 'total_duration': 1_500_000_000, **changes}


def parse(receipt=None, **arguments):
    return native_chat_metrics(terminal() if receipt is None else receipt,
                               expected_model=arguments.pop('expected_model', MODEL),
                               observed_request_duration_ns=arguments.pop(
                                   'observed_request_duration_ns', 2_000_000_000),
                               **arguments)


class NativeChatMetricsTests(unittest.TestCase):
    def test_server_eval_and_observed_rates_have_distinct_intervals(self):
        metrics = parse()
        self.assertIs(type(metrics), NativeChatMetrics)
        self.assertEqual(metrics.server_eval_tokens_per_second, 100.0)
        self.assertEqual(metrics.observed_output_tokens_per_second, 50.0)
        self.assertEqual(metrics.server_total_duration_ns, 1_500_000_000)
        self.assertEqual(metrics.observed_request_duration_ns, 2_000_000_000)

    def test_rates_are_not_rounded_or_replaced_with_guesses(self):
        metrics = parse(terminal(eval_count=1, eval_duration=3_000_000_000,
                                 total_duration=4_000_000_000),
                        observed_request_duration_ns=7_000_000_000)
        self.assertEqual(metrics.server_eval_tokens_per_second, 1 / 3)
        self.assertEqual(metrics.observed_output_tokens_per_second, 1 / 7)
        self.assertNotEqual(metrics.server_eval_tokens_per_second,
                            round(metrics.server_eval_tokens_per_second, 3))

    def test_zero_prompt_is_real_but_zero_output_and_durations_are_unavailable(self):
        self.assertEqual(parse(terminal(prompt_eval_count=0)).prompt_tokens, 0)
        for name in ('eval_count', 'eval_duration', 'total_duration'):
            with self.subTest(name=name), self.assertRaises(MetricsUnavailable):
                parse(terminal(**{name: 0}))
        with self.assertRaises(MetricsUnavailable):
            parse(observed_request_duration_ns=0)

    def test_missing_counters_never_default(self):
        for name in ('prompt_eval_count', 'eval_count', 'eval_duration', 'total_duration'):
            receipt = terminal()
            del receipt[name]
            with self.subTest(name=name), self.assertRaises(MetricsUnavailable):
                parse(receipt)

    def test_counters_require_exact_nonbool_bounded_integers(self):
        bounds = {'prompt_eval_count': 10_000_000, 'eval_count': 10_000_000,
                  'eval_duration': 2**63 - 1, 'total_duration': 2**63 - 1}
        for name, maximum in bounds.items():
            for invalid in (True, False, None, '100', 1.0, -1, maximum + 1,
                            float('nan'), float('inf')):
                with self.subTest(name=name, invalid=repr(invalid)), \
                     self.assertRaises(MetricsUnavailable):
                    parse(terminal(**{name: invalid}))
        for invalid in (True, False, None, '2000000000', 2.0, -1, 2**63,
                        float('nan'), float('inf')):
            with self.subTest(observed=repr(invalid)), self.assertRaises(MetricsUnavailable):
                parse(observed_request_duration_ns=invalid)

    def test_inclusive_bounds_and_eval_total_consistency(self):
        metrics = parse(terminal(prompt_eval_count=10_000_000, eval_count=10_000_000,
                                 eval_duration=2**63 - 1, total_duration=2**63 - 1),
                        observed_request_duration_ns=2**63 - 1)
        self.assertEqual(metrics.prompt_tokens, 10_000_000)
        self.assertTrue(math.isfinite(metrics.server_eval_tokens_per_second))
        self.assertEqual(metrics.server_eval_duration_ns, 2**63 - 1)
        with self.assertRaises(MetricsUnavailable):
            parse(terminal(eval_duration=2_000_000_000, total_duration=1_999_999_999))
        shortest = parse(terminal(eval_count=1, eval_duration=1, total_duration=1),
                         observed_request_duration_ns=1)
        self.assertEqual(shortest.server_eval_tokens_per_second, 1_000_000_000)

    def test_exact_expected_and_reported_model_are_mandatory(self):
        for expected in (None, True, '', 'synthetic-model', 'model:', 'model:tag with space',
                         'x' * 257 + ':tag'):
            with self.subTest(expected=repr(expected)), self.assertRaises(MetricsUnavailable):
                parse(expected_model=expected)
        for reported in (None, True, 7, 'different:7b', 'synthetic-model:other'):
            with self.subTest(reported=repr(reported)), self.assertRaises(MetricsUnavailable):
                parse(terminal(model=reported))
        receipt = terminal()
        del receipt['model']
        with self.assertRaises(MetricsUnavailable):
            parse(receipt)
        self.assertEqual(parse(expected_model='registry.example/team/model:v1',
                               receipt=terminal(model='registry.example/team/model:v1')).model,
                         'registry.example/team/model:v1')

    def test_completion_reason_and_truncation_fail_closed(self):
        for done in (False, 0, 1, 'true', None):
            with self.subTest(done=repr(done)), self.assertRaises(MetricsUnavailable):
                parse(terminal(done=done))
        for reason in ('length', 'error', '', None, True):
            with self.subTest(reason=repr(reason)), self.assertRaises(MetricsUnavailable):
                parse(terminal(done_reason=reason))
        for truncated in (True, 0, 1, None, 'false', 'true'):
            with self.subTest(truncated=repr(truncated)), self.assertRaises(MetricsUnavailable):
                parse(terminal(truncated=truncated))
        self.assertEqual(parse(terminal(truncated=False)).output_tokens, 100)
        self.assertEqual(parse().output_tokens, 100)  # Native response may omit optional flag.
        for field in ('done', 'done_reason'):
            receipt = terminal()
            del receipt[field]
            with self.subTest(missing=field), self.assertRaises(MetricsUnavailable):
                parse(receipt)

    def test_any_error_field_and_nonobject_receipts_are_unavailable(self):
        for error in (None, False, '', 'synthetic failure', {'detail': 'not retained'}):
            with self.subTest(error=repr(error)), self.assertRaises(MetricsUnavailable):
                parse(terminal(error=error))
        for invalid in (None, [], '', 3, True):
            with self.subTest(receipt=repr(invalid)), self.assertRaises(MetricsUnavailable):
                native_chat_metrics(invalid, expected_model=MODEL,
                                    observed_request_duration_ns=2_000_000_000)

    def test_no_prompt_user_or_content_fields_retained_and_input_is_untouched(self):
        receipt = terminal(prompt='Synthetic prompt: never retain', user='synthetic-user',
                           message={'role': 'assistant', 'content': 'Synthetic text: never retain'},
                           response='Synthetic response: never retain',
                           context=[1, 2], session_id='synthetic-session')
        original = deepcopy(receipt)
        metrics = parse(receipt)
        self.assertEqual(receipt, original)
        self.assertEqual(set(asdict(metrics)), {'model', 'prompt_tokens', 'output_tokens',
            'server_eval_duration_ns', 'server_total_duration_ns', 'observed_request_duration_ns'})
        self.assertNotIn('Synthetic', repr(metrics))
        receipt['eval_count'] = 999
        receipt['message']['content'] = 'Changed after parsing'
        self.assertEqual(metrics.output_tokens, 100)

    def test_each_request_returns_fresh_frozen_metrics_without_last_stats(self):
        first = parse()
        second = parse(terminal(eval_count=40))
        third = parse()
        self.assertIsNot(first, second)
        self.assertIsNot(first, third)
        self.assertEqual(first, third)
        self.assertEqual(second.output_tokens, 40)
        self.assertEqual(first.output_tokens, 100)
        with self.assertRaises(FrozenInstanceError):
            first.output_tokens = 999
        with self.assertRaises(MetricsUnavailable):
            parse(terminal(done=False))
        self.assertEqual(parse().output_tokens, 100)

    def test_metadata_only_receipt_is_not_transport_gpu_identity_or_quality_proof(self):
        # A caller can supply this standalone dict without any HTTP/stream event.
        # Successful parsing therefore establishes only the metadata contract.
        metrics = parse(terminal(message={'content': 'Not inspected for answer quality'}))
        self.assertEqual(metrics.output_tokens, 100)
        for authority in ('http_verified', 'stream_verified', 'gpu_verified',
                          'identity', 'consent', 'quality_pass', 'production_admission'):
            self.assertFalse(hasattr(metrics, authority))


if __name__ == '__main__':
    unittest.main()
