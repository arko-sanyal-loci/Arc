"""Pure parsing of reported native-chat timing; no transport or admission.

Server evaluation throughput and caller-observed request throughput use different
intervals. Neither establishes answer quality, physical GPU use, identity,
consent, exact artifact residency, or authorization to dispatch. Callers must
retain raw receipts separately under their own scoped, approved retention policy.
"""
from dataclasses import dataclass
import re


class MetricsUnavailable(ValueError):
    """Required terminal metadata is absent, invalid or inconsistent."""


@dataclass(frozen=True)
class NativeChatMetrics:
    model: str
    prompt_tokens: int
    output_tokens: int
    server_eval_duration_ns: int
    server_total_duration_ns: int
    observed_request_duration_ns: int

    @property
    def server_eval_tokens_per_second(self) -> float:
        return self.output_tokens * 1_000_000_000 / self.server_eval_duration_ns

    @property
    def observed_output_tokens_per_second(self) -> float:
        return self.output_tokens * 1_000_000_000 / self.observed_request_duration_ns


def _integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise MetricsUnavailable(f'invalid {name}')
    return value


def native_chat_metrics(receipt, *, expected_model, observed_request_duration_ns):
    """Parse nonstreaming response or final native-chat stream metadata.

    Caller must separately establish HTTP success, strict/bounded JSON, the whole
    stream's integrity and a monotonic interval from before request to after body
    completion. This function cannot verify where supplied counters came from.
    Missing metadata never becomes a guessed zero, one nanosecond or model name.
    No content, prompts, user identifiers or mutable last_stats are retained.
    """
    if (type(expected_model) is not str or len(expected_model) > 256
            or not re.fullmatch(r'[\w./-]+:[\w.-]+', expected_model)):
        raise MetricsUnavailable('explicit expected model tag required')
    if type(receipt) is not dict or 'error' in receipt:
        raise MetricsUnavailable('missing or failed receipt')
    if type(receipt.get('model')) is not str or receipt['model'] != expected_model:
        raise MetricsUnavailable('reported model mismatch')
    if (receipt.get('done') is not True or receipt.get('done_reason') != 'stop'
            or ('truncated' in receipt and receipt['truncated'] is not False)):
        raise MetricsUnavailable('incomplete or truncated terminal receipt')
    prompt = _integer(receipt.get('prompt_eval_count'), 'prompt tokens', 0, 10_000_000)
    output = _integer(receipt.get('eval_count'), 'output tokens', 1, 10_000_000)
    evaluation = _integer(receipt.get('eval_duration'), 'evaluation duration', 1, 2**63-1)
    total = _integer(receipt.get('total_duration'), 'server total duration', 1, 2**63-1)
    observed = _integer(observed_request_duration_ns, 'observed request duration', 1, 2**63-1)
    if evaluation > total:
        raise MetricsUnavailable('evaluation duration exceeds server total')
    return NativeChatMetrics(expected_model, prompt, output, evaluation, total, observed)
