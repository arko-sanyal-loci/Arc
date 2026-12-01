#!/usr/bin/env python3
"""Portable reference renderer for a deterministic RGB gradient fixture."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns
from typing import Protocol

MAX_EDGE = 1024


def dimensions(width: int, height: int) -> None:
    if not all(type(v) is int and 2 <= v <= MAX_EDGE for v in (width, height)):
        raise ValueError(f"dimensions must be integers from 2 to {MAX_EDGE}")


class Renderer(Protocol):
    """A caller must select a renderer explicitly; no hidden fallback."""

    label: str

    def rgb(self, width: int, height: int) -> bytes: ...


class CpuGradient:
    """Pure Python reference; independent of physical GPU availability."""

    label = "python-cpu"

    def rgb(self, width: int, height: int) -> bytes:
        dimensions(width, height)
        result = bytearray()
        for y in range(height):
            green = 255 * y // (height - 1)
            for x in range(width):
                red = 255 * x // (width - 1)
                result.extend((red, green, (red + green) // 2))
        return bytes(result)


def render(renderer: Renderer, width: int, height: int) -> bytes:
    dimensions(width, height)
    rgb = renderer.rgb(width, height)
    if not isinstance(rgb, bytes) or len(rgb) != width * height * 3:
        raise ValueError("renderer returned an invalid RGB payload")
    return rgb


def ppm(rgb: bytes, width: int, height: int) -> bytes:
    if len(rgb) != width * height * 3:
        raise ValueError("unexpected RGB payload length")
    return f"P6\n{width} {height}\n255\n".encode("ascii") + rgb


def capabilities() -> dict:
    return {
        "fixture": "rgb-gradient",
        "backend": CpuGradient.label,
        "hardware_probe": "not attempted",
        "accelerator_supported": False,
        "python": platform.python_version(),
        "platform": sys.platform,
    }


def benchmark(renderer: Renderer, width: int, height: int, runs: int, warmup: int) -> dict:
    if type(runs) is not int or not 1 <= runs <= 30 or type(warmup) is not int or not 0 <= warmup <= 5:
        raise ValueError("runs must be 1–30; warm-up must be 0–5")
    dimensions(width, height)
    if width * height * (runs + warmup) > 16_777_216:
        raise ValueError("pixel-work budget exceeded")
    for _ in range(warmup):
        render(renderer, width, height)
    timings = []
    digest = None
    for _ in range(runs):
        start = perf_counter_ns()
        rgb = render(renderer, width, height)
        timings.append((perf_counter_ns() - start) / 1e6)
        current = sha256(rgb).hexdigest()
        if digest is not None and current != digest:
            raise ValueError("benchmark outputs differ")
        digest = current
    ms = sorted(timings)
    return {
        "backend": renderer.label,
        "timed_scope": "RGB generation and output size validation only; excludes I/O and hashing",
        "width": width, "height": height, "runs": runs, "warmup": warmup,
        "samples_ms": timings, "median_ms": median(timings),
        "p95_ms": ms[(95 * len(ms) + 99) // 100 - 1],
        "rgb_sha256": digest,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("capabilities", help="show reference backend, no physical probe")
    out = sub.add_parser("render", help="write new binary PPM image; refuses overwrite")
    bench = sub.add_parser("benchmark", help="measure local CPU fixture only")
    for cmd in (out, bench):
        cmd.add_argument("--width", default=64, type=int)
        cmd.add_argument("--height", default=64, type=int)
    out.add_argument("output", type=Path)
    bench.add_argument("--runs", type=int, default=5)
    bench.add_argument("--warmup", type=int, default=1)
    args = parser.parse_args(argv)
    try:
        impl = CpuGradient()
        if args.action == "capabilities":
            print(json.dumps(capabilities(), indent=2))
        elif args.action == "render":
            image = ppm(render(impl, args.width, args.height), args.width, args.height)
            with args.output.open("xb") as sink:
                sink.write(image)
        else:
            print(json.dumps(benchmark(impl, args.width, args.height, args.runs, args.warmup), indent=2))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
