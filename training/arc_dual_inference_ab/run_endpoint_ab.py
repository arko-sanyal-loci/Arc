#!/usr/bin/env python3
"""Paired A/B runner for OpenAI-compatible inference endpoints.

Sends identical prompts and generation settings to two endpoints in randomized
order. This records observations only; it does not score response quality.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def _validated_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.username or parsed.password or parsed.query or parsed.fragment or
            parsed.path not in ("", "/", "/v1", "/v1/") or not parsed.hostname):
        raise ValueError("endpoint must be a base URL with at most a /v1 path, no credentials or query")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("HTTP endpoints must be loopback; use an SSH tunnel or HTTPS")
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("endpoint must use HTTP loopback or HTTPS")
    return value.rstrip("/")


def _git_revision() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def load_prompts(path: str | Path) -> list[dict[str, str]]:
    """Read JSONL records with `prompt` and optional `id` fields."""
    prompts = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on prompt line {number}: {exc}") from exc
        if not isinstance(item, dict) or not isinstance(item.get("prompt"), str):
            raise ValueError(f"Prompt line {number} must be an object with a string 'prompt'")
        prompt = item["prompt"]
        prompts.append({
            "id": str(item.get("id", f"prompt-{number}")),
            "prompt": prompt,
            "sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        })
    if not prompts:
        raise ValueError("Prompt file contains no prompts")
    return prompts


def request_completion(
    base_url: str, model: str, prompt: str, *, max_tokens: int,
    temperature: float, api_key: str | None, timeout: float,
) -> dict[str, Any]:
    """Call one OpenAI-compatible /chat/completions endpoint and normalize data."""
    url = _validated_base_url(base_url) + "/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = response.status
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_RESPONSE_BYTES + 1)
        elapsed_ms = (time.perf_counter() - started) * 1000
        return {"ok": False, "http_status": exc.code, "latency_ms": round(elapsed_ms, 3),
                "error": body.decode("utf-8", errors="replace")[:4000]}
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("endpoint response exceeds 4 MiB")
    elapsed_ms = (time.perf_counter() - started) * 1000
    data = json.loads(body)
    choices = data.get("choices") or []
    message = choices[0].get("message", {}) if choices else {}
    content = message.get("content", "")
    if isinstance(content, list):
        content = "".join(block.get("text", "") for block in content if isinstance(block, dict))
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    usage = data.get("usage") or {}
    return {
        "ok": True,
        "http_status": status,
        "latency_ms": round(elapsed_ms, 3),
        "response": content,
        "response_chars": len(content),
        "reported_tokens": {
            "prompt": usage.get("prompt_tokens"),
            "completion": usage.get("completion_tokens"),
            "total": usage.get("total_tokens"),
        },
        "finish_reason": choices[0].get("finish_reason") if choices else None,
        "response_id": data.get("id"),
    }


def run_pairs(args: argparse.Namespace) -> list[dict[str, Any]]:
    prompts = load_prompts(args.prompts)
    rng = random.Random(args.seed)
    endpoints = {
        "A": {"label": args.a_label, "url": args.a_base_url, "key": os.environ.get(args.a_api_key_env) if args.a_api_key_env else None},
        "B": {"label": args.b_label, "url": args.b_base_url, "key": os.environ.get(args.b_api_key_env) if args.b_api_key_env else None},
    }
    records = []
    for pair_index, item in enumerate(prompts, 1):
        order = ["A", "B"]
        rng.shuffle(order)
        outcomes: dict[str, Any] = {}
        for side in order:
            endpoint = endpoints[side]
            try:
                result = request_completion(
                    endpoint["url"], args.model, item["prompt"],
                    max_tokens=args.max_tokens, temperature=args.temperature,
                    api_key=endpoint["key"], timeout=args.timeout,
                )
            except Exception as exc:  # preserve pair even for failed endpoint
                result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            outcomes[side] = {"label": endpoint["label"], "base_url": endpoint["url"], **result}
        records.append({
            "schema": "arc-inference-ab-v1",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "git_revision": _git_revision(),
            "pair_index": pair_index,
            "prompt_id": item["id"],
            "prompt_sha256": item["sha256"],
            "prompt": item["prompt"],
            "model": args.model,
            "settings": {"max_tokens": args.max_tokens, "temperature": args.temperature, "stream": False},
            "seed": args.seed,
            "request_order": order,
            "endpoints": outcomes,
            "quality_scoring": "none",
        })
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompts", required=True, help="JSONL, each line: {\"id\":..., \"prompt\":...}")
    parser.add_argument("--a-base-url", required=True)
    parser.add_argument("--b-base-url", required=True)
    parser.add_argument("--a-label", default="staged")
    parser.add_argument("--b-label", default="main")
    parser.add_argument("--a-api-key-env", default=None, help="Environment variable name for endpoint A key")
    parser.add_argument("--b-api-key-env", default=None, help="Environment variable name for endpoint B key")
    parser.add_argument("--model", required=True, help="Same model identifier sent to both endpoints")
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", required=True, help="JSONL output path; responses and prompt text are recorded")
    args = parser.parse_args(argv)
    if args.max_tokens < 1 or args.timeout <= 0:
        parser.error("--max-tokens and --timeout must be positive")
    records = run_pairs(args)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(output, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Wrote {len(records)} paired observations to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
