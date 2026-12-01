# Shader Fixture Engine

A small standalone Python standard-library reference renderer. The generic RGB
gradient fixture is generated from pixel coordinates; no input images, private
libraries, weights, logos or network calls are used. PPM is an output image,
not a required asset or dependency. Python 3.10+.

## Try it locally

```sh
python3 shader_fixture.py capabilities
python3 shader_fixture.py render sample.ppm --width 128 --height 128
python3 shader_fixture.py benchmark --width 128 --height 128 --warmup 2 --runs 10
python3 -B -m unittest discover -s tests -v
```

The renderer does not overwrite existing files. `capabilities` reports Python
and the platform only; it performs no GPU/driver discovery, network operation
or collection of host identifiers. Versioned portable fixtures are useful for
learning and validating a rendering interface, not proof of accelerator
capability.

## Explicit backend contract

`Renderer.rgb(width, height)` returns exactly three 8-bit RGB bytes per pixel.
A caller supplies the implementation explicitly to `render`; the CLI only
selects the bundled CPU renderer. An invalid payload is rejected. There is
no auto-detection or fallback from a failed implementation.

## Benchmarks and release gates

The built-in benchmark reports local CPU generation samples, median, nearest-
rank p95, a reproducibility digest and scope. It excludes hashing and file I/O.
Warm-ups are not timed. Keep backend, Python version, input dimensions and
host workload matched before comparing runs.

There is no GPU renderer in this module. A future accelerator should first
pass matched-pixel fixtures and explicit device identification, then use a
separate benchmark with synchronization, data transfer and warm/cold results.
Do not infer GPU execution from capability output or CPU timings.

This package does not state or select a distribution license; repository
visibility does not itself grant redistribution or licensing permissions.
