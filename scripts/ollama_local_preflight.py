#!/usr/bin/env python3
"""Run on the VPS itself. Read-only by default; explicit pull/smoke are gated."""
from __future__ import annotations

import argparse
import http.client
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

MODEL = "qwen3:1.7b-q4_K_M"
GIB = 1024 ** 3
MAX_RESPONSE = 2 * 1024 * 1024


def get_json(path, body=None, timeout=5):
    if path not in {"/api/tags", "/api/ps", "/api/version", "/api/chat", "/api/pull"}:
        raise ValueError("unsupported endpoint")
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request("POST" if body is not None else "GET", path,
                     body=json.dumps(body) if body is not None else None,
                     headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read(MAX_RESPONSE + 1)
        if response.status != 200 or len(data) > MAX_RESPONSE:
            raise RuntimeError("Ollama response rejected")
        obj = json.loads(data)
        if not isinstance(obj, dict) or obj.get("error"):
            raise RuntimeError("Ollama returned an invalid response")
        return obj
    finally:
        conn.close()


def run_readonly(args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=10).stdout


def verify_local_service():
    pid = run_readonly(["systemctl", "show", "ollama.service", "-p", "MainPID", "--value"]).strip()
    if not pid.isdecimal() or int(pid) < 2:
        raise RuntimeError("local ollama.service is not running")
    if Path(f"/proc/{pid}/exe").resolve(strict=True).name != "ollama":
        raise RuntimeError("service PID is not the expected Ollama executable")
    listeners = run_readonly(["ss", "-H", "-ltnp", "sport = :11434"]).splitlines()
    if not listeners:
        raise RuntimeError("Ollama listener not found")
    addresses = []
    for line in listeners:
        parts = line.split()
        if len(parts) < 5 or parts[3] not in {"127.0.0.1:11434", "[::1]:11434"}:
            raise RuntimeError("Ollama is not restricted to a loopback listener")
        if not re.search(rf"\bpid={pid}(?:,|\))", line):
            raise RuntimeError("listener ownership not proven; run from authorized local operator account")
        addresses.append(parts[3])
    if "127.0.0.1:11434" not in addresses:
        raise RuntimeError("IPv4 local endpoint is unavailable")
    return {"pid": int(pid), "listeners": addresses}


def available_memory():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("available memory cannot be determined")


def models(path):
    result = get_json(path).get("models")
    if not isinstance(result, list) or not all(isinstance(row, dict) for row in result):
        raise RuntimeError("invalid model inventory")
    return result


def find_model(rows):
    matches = [m for m in rows if m.get("name") == MODEL]
    if len(matches) != 1:
        raise RuntimeError("exact pilot model missing or ambiguous")
    m = matches[0]
    if not isinstance(m.get("digest"), str) or not re.fullmatch(r"[0-9a-f]{64}", m["digest"]):
        raise RuntimeError("model digest is missing or invalid")
    return m


def require_idle():
    if models("/api/ps"):
        raise RuntimeError("existing loaded models detected; do not disturb live workloads")
    if available_memory() < 4 * GIB:
        raise RuntimeError("less than 4 GiB available RAM; pilot admission denied")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pull", action="store_true", help="explicitly pull the approved CPU pilot model")
    ap.add_argument("--model-store", type=Path, help="operator-verified existing Ollama model-store directory")
    ap.add_argument("--smoke", action="store_true", help="run one bounded CPU-only synthetic prompt")
    args = ap.parse_args()
    try:
        service = verify_local_service()
        inventory = models("/api/tags")
        running = models("/api/ps")
        report = {"local_service": service, "version": get_json("/api/version").get("version"),
                  "available_ram_bytes": available_memory(),
                  "installed": [{k: m.get(k) for k in ("name", "size", "digest")} for m in inventory],
                  "loaded": [{k: m.get(k) for k in ("name", "digest", "size_vram")} for m in running],
                  "pilot": MODEL, "pilot_smoke_passed": False}
        if args.pull and not any(m.get("name") == MODEL for m in inventory):
            require_idle()
            if not args.model_store or not args.model_store.is_dir():
                raise RuntimeError("provide the actual existing model-store directory before pulling")
            if shutil.disk_usage(args.model_store).free < 5 * GIB:
                raise RuntimeError("less than 5 GiB free at the verified model store")
            result = get_json("/api/pull", {"model": MODEL, "stream": False}, timeout=900)
            if result.get("status") != "success":
                raise RuntimeError("model pull was not confirmed")
            inventory = models("/api/tags")
            report["pulled"] = True
            report["installed"] = [{k: m.get(k) for k in ("name", "size", "digest")} for m in inventory]
        if args.smoke:
            require_idle()
            installed = find_model(inventory)
            response = get_json("/api/chat", {
                "model": MODEL, "messages": [{"role": "user", "content": "Reply with the number 4 only: 2+2."}],
                "stream": False, "think": False, "keep_alive": "2m",
                "options": {"num_gpu": 0, "num_ctx": 2048, "num_predict": 32, "temperature": 0}}, timeout=90)
            actual = find_model(models("/api/ps"))
            if (response.get("model") != MODEL or response.get("done") is not True
                    or actual["digest"] != installed["digest"]
                    or type(actual.get("size_vram")) is not int or actual["size_vram"] != 0
                    or response.get("message", {}).get("content", "").strip().rstrip(".") != "4"):
                raise RuntimeError("CPU residency, model identity or smoke output failed verification")
            count, duration = response.get("eval_count"), response.get("eval_duration")
            if type(count) is not int or type(duration) is not int or count < 1 or duration < 1:
                raise RuntimeError("model usage counters missing")
            report["smoke"] = {"digest": actual["digest"], "size_vram": 0,
                               "eval_count": count, "eval_duration_ns": duration,
                               "tokens_per_second": count * 1e9 / duration}
            report["pilot_smoke_passed"] = True  # never full runtime authorization
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        print(json.dumps({"pilot_smoke_passed": False, "error": type(exc).__name__, "reason": str(exc) if isinstance(exc, RuntimeError) else "local preflight operation failed"}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
