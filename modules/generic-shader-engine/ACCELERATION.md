# Hardware acceleration roadmap

## Compare like with like

| System | Role | What is comparable |
| --- | --- | --- |
| This module | Deterministic CPU pixel fixture and an explicit renderer interface | Byte-for-byte parity, throughput and transfer overhead for the same fixture |
| Blender EEVEE | Interactive GPU preview and physically based materials | Whole-frame time at fixed resolution and scene settings; not equivalent to this fixture |
| Blender Cycles | Path-traced final rendering | End-to-end frame time and visual error vs. a fixed reference render |

The reference module is not a Blender replacement, a path tracer or a generator
of images from conversation. Use a real renderer for photoreal work. Keep this
module as the guardrail for compute backend correctness.

## Implementation sequence

1. Add a Vulkan compute backend for one fixed storage-buffer kernel. Use explicit
   physical-device selection, per-device allocation proofs and staging copies.
   First match the CPU RGB byte digest on known small, nonaligned test sizes.
2. Select **separate** Intel and NVIDIA workers, with one queue and memory
   budget per card. Assign independent frames or tiles with disjoint write
   ranges. Do not sum their memory into one budget. Initially copy results to
   host memory and combine in stable tile order.
3. Benchmark CPU, Intel-only, NVIDIA-only and both concurrently on identical
   inputs. Warm-ups separate. Record driver/backend identities, median and p95
   end-to-end and dispatch-only time, upload/download, bytes transferred,
   per-device peak memory, output equality, errors and any fallback. Reject
   result labels if the selected device is not verified.
4. Add a ray-traced backend only after the compute parity path works. For
   Blender comparisons, use a deterministic fixed scene, resolution, seed,
   samples and denoiser settings. Render single-vendor first: Cycles supports
   Intel oneAPI and NVIDIA CUDA/OptiX as device backends; the presence of both
   does not imply a single cross-vendor render or pooled VRAM.

This branch does not implement Vulkan dispatch, vendor workers or ray tracing.
The only runtime measurement here is a synthetic CPU fixture. No private shader
library, vendor binaries, model weights or generated assets are included.

## Primary references

- [Blender Cycles GPU rendering and device backends](https://docs.blender.org/manual/en/5.0/render/cycles/gpu_rendering.html)
- [Blender EEVEE render model](https://docs.blender.org/manual/en/5.4/render/eevee/index.html)
- [Khronos Vulkan dispatch specification](https://github.com/KhronosGroup/Vulkan-Docs/blob/main/chapters/dispatch.adoc)
