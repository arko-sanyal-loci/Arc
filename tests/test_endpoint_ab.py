import json
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
import pytest

from training.arc_dual_inference_ab import run_endpoint_ab as harness


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _limit=None):
        return self.body


def test_request_records_text_usage_and_shared_settings():
    fake = FakeResponse({"id": "resp-1", "choices": [{"message": {"content": "answer"}, "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}})
    with patch.object(harness.urllib.request, "urlopen", return_value=fake) as open_url:
        result = harness.request_completion("http://127.0.0.1:1111/v1", "model-x", "hello", max_tokens=10,
                                            temperature=0.25, api_key="secret", timeout=5)
    request = open_url.call_args.args[0]
    payload = json.loads(request.data)
    assert request.full_url == "http://127.0.0.1:1111/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer secret"
    assert payload["model"] == "model-x"
    assert payload["messages"] == [{"role": "user", "content": "hello"}]
    assert payload["max_tokens"] == 10 and payload["temperature"] == 0.25
    assert result["response"] == "answer"
    assert result["reported_tokens"]["total"] == 4
    assert result["response_chars"] == 6


def test_pair_order_is_seeded_and_identical_config_used(tmp_path: Path):
    prompt_file = tmp_path / "prompts.jsonl"
    prompt_file.write_text('{"id":"p1","prompt":"same prompt"}\n', encoding="utf-8")
    args = Namespace(prompts=str(prompt_file), seed=42, a_label="rtx-only", b_label="dual",
                     a_base_url="http://a/v1", b_base_url="http://b/v1",
                     a_api_key_env=None, b_api_key_env=None, model="same-model",
                     max_tokens=77, temperature=0.0, timeout=10)
    seen = []

    def fake_call(url, model, prompt, **kwargs):
        seen.append((url, model, prompt, kwargs))
        return {"ok": True, "response": url, "response_chars": len(url),
                "reported_tokens": {"prompt": 2, "completion": 2, "total": 4}}

    with patch.object(harness, "request_completion", side_effect=fake_call):
        first = harness.run_pairs(args)
    seen.clear()
    with patch.object(harness, "request_completion", side_effect=fake_call):
        second = harness.run_pairs(args)
    assert first[0]["request_order"] == second[0]["request_order"]
    assert {call[1] for call in seen} == {"same-model"}
    assert {call[2] for call in seen} == {"same prompt"}
    assert all(call[3]["max_tokens"] == 77 and call[3]["temperature"] == 0 for call in seen)
    assert first[0]["quality_scoring"] == "none"
    assert first[0]["prompt_sha256"]
    assert set(first[0]["endpoints"]) == {"A", "B"}


def test_inference_endpoint_rejects_remote_plain_http_and_embedded_credentials():
    with pytest.raises(ValueError):
        harness._validated_base_url("http://example.com/v1")
    with pytest.raises(ValueError):
        harness._validated_base_url("https://user:secret@example.com/v1")
    assert harness._validated_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
