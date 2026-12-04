from core.message_budget import budget_messages


def test_long_history_preserves_system_and_latest_user_exactly():
    system = "Keep exact source citations and never reveal credentials."
    old = "The earlier record has ID 12345 and a dated finding. " * 80
    latest = "What happened to ID 12345? Include the date and uncertainty."
    source = [
        {"role": "system", "content": system},
        {"role": "user", "content": old},
        {"role": "assistant", "content": old},
        {"role": "user", "content": latest},
    ]
    result = budget_messages(source, max_tokens=220)
    assert result.sent_tokens <= 220
    assert result.messages[0] == source[0]
    assert result.messages[-1] == source[-1]
    assert result.compressed_turns + result.omitted_turns > 0
    assert source[1]["content"] == old  # caller data is unchanged


def test_oversize_latest_turn_is_signaled_without_truncation():
    latest = "uncompressible latest user turn " * 200
    result = budget_messages([{"role": "user", "content": latest}], max_tokens=20)
    assert result.budget_exceeded_by_protected_text
    assert result.messages[0]["content"] == latest
