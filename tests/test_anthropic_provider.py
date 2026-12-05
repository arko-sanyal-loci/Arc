"""Direct Claude provider tests; no external requests or credentials."""

import json
from unittest.mock import patch

import pytest

from core.api_provision import (
    APIKeys, APIProvisioner, ChatMessage, CompletionRequest, Provider,
    ProviderHealth, _ping_provider,
)


class FakeResponse:
    def __init__(self, data=None, lines=(), status=200):
        self.data = data or {}
        self.content = self
        self.lines = lines
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    async def json(self):
        return self.data

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    def __aiter__(self):
        return self._lines().__aiter__()

    async def _lines(self):
        for line in self.lines:
            yield line.encode()


class FakeSession:
    def __init__(self, response):
        self.responses = response if isinstance(response, list) else [response]
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def test_key_file_takes_precedence_and_requires_private_mode(tmp_path, monkeypatch):
    key_path = tmp_path / "anthropic.key"
    key_path.write_text("  test-file-key\n")
    key_path.chmod(0o600)
    monkeypatch.setenv("ARC_ANTHROPIC_KEY", "test-env-key")
    monkeypatch.setenv("ARC_ANTHROPIC_KEY_FILE", str(key_path))
    assert APIKeys.from_env().anthropic == "test-file-key"
    assert APIKeys.from_config(str(tmp_path / "missing.yaml")).anthropic == "test-file-key"

    key_path.chmod(0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        APIKeys.from_env()
    key_path.chmod(0o600)
    symlink = tmp_path / "key-link"
    symlink.symlink_to(key_path)
    monkeypatch.setenv("ARC_ANTHROPIC_KEY_FILE", str(symlink))
    with pytest.raises(ValueError, match="cannot be read securely"):
        APIKeys.from_env()


def test_direct_anthropic_is_never_implicit_fallback():
    provisioner = APIProvisioner(APIKeys(anthropic="test-key"))
    provisioner._health = {
        Provider.ANTHROPIC: ProviderHealth(Provider.ANTHROPIC, reachable=True),
        Provider.LOCAL_INTEL: ProviderHealth(Provider.LOCAL_INTEL, reachable=False),
    }
    assert provisioner._pick_provider(Provider.LOCAL) == Provider.LOCAL
    assert provisioner._pick_provider(Provider.LOCAL_INTEL) != Provider.ANTHROPIC
    assert provisioner._pick_provider(Provider.ANTHROPIC) == Provider.ANTHROPIC


@pytest.mark.asyncio
async def test_unconfigured_provider_does_not_make_request():
    provisioner = APIProvisioner(APIKeys())
    result = await provisioner.complete(CompletionRequest(
        messages=[ChatMessage("user", "Hello")], provider=Provider.ANTHROPIC,
    ))
    assert "not configured" in result.error


@pytest.mark.asyncio
async def test_complete_uses_native_messages_api_and_parses_usage():
    response = FakeResponse({
        "content": [{"type": "text", "text": "Hello"}, {"type": "thinking", "thinking": "hidden"},
                    {"type": "text", "text": " there"}],
        "usage": {"input_tokens": 12, "output_tokens": 3},
    })
    session = FakeSession(response)
    provisioner = APIProvisioner(APIKeys(anthropic="test-key"))
    provisioner._session = session
    request = CompletionRequest(
        messages=[ChatMessage("system", "Be concise"), ChatMessage("user", "Hi")],
        provider=Provider.ANTHROPIC,
    )
    with patch("core.orientation.orient_messages", side_effect=lambda messages, profile, **kwargs: messages):
        result = await provisioner.complete(request)

    assert result.content == "Hello there"
    assert result.tokens_used == 15
    url, options = session.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert options["headers"]["x-api-key"] == "test-key"
    assert options["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in options["headers"]
    assert options["json"]["system"] == [{"type": "text", "text": "Be concise", "cache_control": {"type": "ephemeral"}}]
    assert options["json"]["messages"] == [{"role": "user", "content": "Hi"}]
    assert options["json"]["stream"] is False


@pytest.mark.asyncio
async def test_stream_uses_native_text_deltas():
    events = [
        'event: content_block_start\n',
        'data: ' + json.dumps({"type": "content_block_start", "content_block": {"type": "text", "text": ""}}) + '\n',
        'data: ' + json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}}) + '\n',
        'data: ' + json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": " world"}}) + '\n',
        'data: ' + json.dumps({"type": "message_stop"}) + '\n',
    ]
    session = FakeSession(FakeResponse(lines=events))
    provisioner = APIProvisioner(APIKeys(anthropic="test-key"))
    provisioner._session = session
    request = CompletionRequest(messages=[ChatMessage("user", "Hi")], provider=Provider.ANTHROPIC)
    with patch("core.orientation.orient_messages", side_effect=lambda messages, profile, **kwargs: messages):
        chunks = [chunk async for chunk in provisioner.stream(request)]
    assert chunks == ["Hello", " world"]
    assert session.calls[0][1]["json"]["stream"] is True


@pytest.mark.asyncio
async def test_native_tools_replay_across_multiple_rounds():
    session = FakeSession([
        FakeResponse({"content": [
            {"type": "text", "text": "Checking."},
            {"type": "tool_use", "id": "one", "name": "arc_calculate",
             "input": {"operation": "add", "a": 2, "b": 3}},
            {"type": "tool_use", "id": "two", "name": "scratch_write",
             "input": {"key": "sum", "value": "5"}},
        ], "usage": {"input_tokens": 10, "output_tokens": 5}}),
        FakeResponse({"content": [
            {"type": "tool_use", "id": "three", "name": "scratch_read", "input": {"key": "sum"}},
        ], "usage": {"input_tokens": 20, "output_tokens": 4}}),
        FakeResponse({"content": [{"type": "text", "text": "The answer is 5."}],
                      "usage": {"input_tokens": 24, "output_tokens": 6}}),
    ])
    provisioner = APIProvisioner(APIKeys(anthropic="test-key"))
    provisioner._session = session
    schemas = [
        {"type": "function", "function": {"name": name, "description": name,
         "parameters": {"type": "object", "properties": {}}}}
        for name in ("arc_calculate", "scratch_write", "scratch_read")
    ]
    request = CompletionRequest(
        messages=[ChatMessage("system", "Be concise"), ChatMessage("user", "Calculate and remember")],
        provider=Provider.ANTHROPIC, tools=schemas,
    )
    with patch("core.orientation.orient_messages", side_effect=lambda messages, profile, **kwargs: messages):
        first = await provisioner.complete(request)
        assert first.content == "Checking."
        assert [call["id"] for call in first.tool_calls] == ["one", "two"]
        assert json.loads(first.tool_calls[0]["function"]["arguments"])["a"] == 2
        first_payload = session.calls[0][1]["json"]
        assert [tool["name"] for tool in first_payload["tools"]] == [
            "arc_calculate", "scratch_write", "scratch_read",
        ]
        assert first_payload["tools"][-1]["cache_control"] == {"type": "ephemeral"}
        assert first_payload["tools"][0]["input_schema"] == {"type": "object", "properties": {}}
        assert all("function" not in tool for tool in first_payload["tools"])

        request.messages.extend([
            ChatMessage("assistant", first.content, tool_calls=first.tool_calls),
            ChatMessage("tool", '{"result": "5"}', tool_call_id="one"),
            ChatMessage("tool", '{"ok": true}', tool_call_id="two"),
        ])
        second = await provisioner.complete(request)
        assert [call["id"] for call in second.tool_calls] == ["three"]
        second_messages = session.calls[1][1]["json"]["messages"]
        assert second_messages[1] == {"role": "assistant", "content": [
            {"type": "text", "text": "Checking."},
            {"type": "tool_use", "id": "one", "name": "arc_calculate",
             "input": {"operation": "add", "a": 2, "b": 3}},
            {"type": "tool_use", "id": "two", "name": "scratch_write",
             "input": {"key": "sum", "value": "5"}},
        ]}
        assert second_messages[2] == {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "one", "content": '{"result": "5"}'},
            {"type": "tool_result", "tool_use_id": "two", "content": '{"ok": true}'},
        ]}

        request.messages.extend([
            ChatMessage("assistant", second.content, tool_calls=second.tool_calls),
            ChatMessage("tool", '{"value": "5"}', tool_call_id="three"),
        ])
        final = await provisioner.complete(request)
        assert final.content == "The answer is 5."
        assert final.tool_calls == []
        assert session.calls[2][1]["json"]["messages"][-1]["content"][0]["tool_use_id"] == "three"


@pytest.mark.asyncio
async def test_stream_rejects_tool_advertisement_without_request():
    provisioner = APIProvisioner(APIKeys(anthropic="test-key"))
    request = CompletionRequest(
        messages=[ChatMessage("user", "Hi")], provider=Provider.ANTHROPIC,
        tools=[{"type": "function", "function": {"name": "lookup"}}],
    )
    with pytest.raises(RuntimeError, match="non-streaming tool loop"):
        _ = [chunk async for chunk in provisioner.stream(request)]


@pytest.mark.asyncio
async def test_health_skips_unconfigured_anthropic():
    session = FakeSession(FakeResponse())
    health = await _ping_provider(session, Provider.ANTHROPIC, APIKeys())
    assert not health.reachable
    assert session.calls == []
