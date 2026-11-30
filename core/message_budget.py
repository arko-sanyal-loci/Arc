"""Bound long model input while preserving system text and the latest user turn."""

from __future__ import annotations

from dataclasses import dataclass

from core.context_compressor import TfidfCompressor, approx_tokens


@dataclass(frozen=True)
class BudgetResult:
    messages: list[dict[str, str]]
    original_tokens: int
    sent_tokens: int
    compressed_turns: int
    omitted_turns: int
    budget_exceeded_by_protected_text: bool


def budget_messages(messages: list[dict[str, str]], max_tokens: int) -> BudgetResult:
    """Compress older turns using LOCI TF-IDF, then omit oldest if needed.

    System/developer messages and the latest user message are never rewritten
    or omitted. If these alone exceed the budget, the caller sees an explicit
    flag and must handle that case rather than silently truncate them.
    """
    copied = [{"role": m["role"], "content": m["content"]} for m in messages]
    original = sum(approx_tokens(m["content"]) for m in copied)
    if max_tokens <= 0 or original <= max_tokens:
        return BudgetResult(copied, original, original, 0, 0, False)

    latest_user = next((i for i in range(len(copied) - 1, -1, -1)
                        if copied[i]["role"] == "user"), None)
    protected = {i for i, m in enumerate(copied)
                 if m["role"] in {"system", "developer"}}
    if latest_user is not None:
        protected.add(latest_user)
    protected_tokens = sum(approx_tokens(copied[i]["content"]) for i in protected)
    if protected_tokens > max_tokens:
        return BudgetResult(copied, original, original, 0, 0, True)

    query = copied[latest_user]["content"] if latest_user is not None else ""
    compressor = TfidfCompressor()
    compressed = 0
    for i, message in enumerate(copied):
        if i in protected or approx_tokens(message["content"]) < 80:
            continue
        before = message["content"]
        candidate = compressor.compress(before, query=query,
                                        max_tokens=max(32, approx_tokens(before) // 2)).text
        if candidate and approx_tokens(candidate) < approx_tokens(before):
            message["content"] = candidate
            compressed += 1

    sent = sum(approx_tokens(m["content"]) for m in copied)
    omitted = 0
    for i in range(len(copied)):
        if sent <= max_tokens:
            break
        if i in protected:
            continue
        sent -= approx_tokens(copied[i]["content"])
        copied[i]["role"] = "_omitted"
        omitted += 1
    copied = [m for m in copied if m["role"] != "_omitted"]
    return BudgetResult(copied, original, sent, compressed, omitted, False)
