# Optional OptiX audiovisual stage

Reviewed 5 December 2026. This stage adds `core.optix_av.OptixAVPipeline` and a
fixed synthetic scene worker. It connects an actual OptiX frame-render path to
timestamped PNG/PCM packets and a playable H264/AAC clip. **It is disabled by
default and is not a live camera, microphone or WebRTC service.** Existing Arc
recording, login and private-media routes are unchanged.

## Which engine does what

- **OptiX through Blender Cycles:** synthetic 3D frames on the NVIDIA GPU. Its
  render denoiser is designed for rendered Monte Carlo images; this stage does
  not use it to claim webcam enhancement, object recognition or speech cleanup.
  [NVIDIA OptiX](https://developer.nvidia.com/rtx/ray-tracing/optix).
- **Audio:** one second of generated 48 kHz mono PCM, with a quiet 440 Hz tone and
  fades. No capture or playback device opens. Real noise suppression/echo removal
  needs a separately qualified audio backend, such as a compatible AFX deployment;
  that SDK and its models were not installed or tested here.
  [NVIDIA audio-effects documentation](https://docs.nvidia.com/maxine/).
- **Encoding:** Blender's built-in FFmpeg software H264/AAC encoder. NVENC/NVDEC
  are separate video codec hardware paths and were not used or claimed available.
  [NVIDIA Video Codec SDK](https://developer.nvidia.com/video-codec-sdk).

No paid/cloud fallback, model weights, SDK download, system driver update or
service reconfiguration is introduced by these files. The existing verified
portable Blender 4.5.17 LTS supplies the demonstrated OptiX implementation.

## Data path and contract

```mermaid
flowchart LR
    A[Current operation authorization] --> B[Device reservation]
    B --> C[Fixed synthetic scene / OptiX]
    C --> D[24 PNG frames with source hashes]
    E[Generated 48000-sample PCM] --> F[Exact rational A/V timeline]
    D --> F
    F --> G[Pull-based Arc PNG / PCM chunks]
    D --> H[Blender software H264 / AAC mux]
    E --> H
    H --> I[One-second demonstration clip]
```

The worker has no arbitrary blend-file, asset, Python-script, network or model
inputs. It renders 24 frames at 320×180 and four samples, selects the exact RTX
5060 Ti OptiX device, disables CPU Cycles devices, creates a WAV and muxes a clip.
The configured scene bytes must match their trusted SHA256; the adapter copies
them into a fresh owner-private job directory before launch. Blender runs with
factory startup, automatic execution disabled, no audio device and explicit
Python-error exit status. The receipt is bound to that exact scene hash.

`render()` returns only a pipeline-issued opaque result. `chunks()` validates
receipt/artifact hashes and yields 24 pairs: one PNG and 2,000 PCM samples, both
at `Fraction(index, 24)` with duration `Fraction(1, 24)`. The PCM payload format is
mono signed16 little-endian, 48 kHz. Source hashes refer to the original generated
PNG/WAV artifacts. This is pull-based replay **after render completion**; it does
not claim zero-copy, GPU audio processing or real-time frame production. At most
four result handles are retained; forgetting a handle stops subsequent yields
without deleting its artifacts.

## Authorization, device and cancellation boundary

The constructor needs trusted server-owned `authorize` and `admit` callbacks.
Neither request data nor a profile label may supply them. The authorizer must
validate current issuer/subject, principal/workspace and purpose-specific consent
for `render-synthetic-av`; it returns an immutable `AVBinding`. That binding is
rechecked during the job and before every video/audio yield. A consent revision
change, revocation or account change stops further admission. Credentials are not
logged or sent to Blender. This interface is **not** an OAuth or consent service.

The device broker must reserve the actual NVIDIA device and return a release
callback receiving cleanup certainty. A free-memory observation alone is not a
shared reservation. Intel and NVIDIA memory are not pooled. The adapter confirms
that the entire fresh worker process group is gone before releasing it as known;
ambiguous cleanup/release quarantines this adapter instead of retrying. An
independent watchdog stops the worker at its 90-second budget even if a polling
callback stalls. Authorization/admission callbacks must still be bounded: the
watchdog cannot force arbitrary blocked Python code to return. External consent
revocation is not atomic with an in-flight GPU operation or an already delivered
chunk. Same-UID code, the configured binary and trusted callbacks remain trusted.

No new media route is whitelisted through protected OIDC. Existing local admin
storage consent is not reused as human processing permission. Before any live
input, implement real current Google issuer/sub policy, separate capture,
processing, storage and publishing consent, visible stop controls and actual
broker/stream transport integration. Camera/microphone permission cards remain
separate. No device was activated for this demonstration.

## Measured demonstration and limits

One successful local GPU job produced all 24 distinct PNGs, exact source audio
and a playable MP4. An earlier launch failed before device selection because of
an incorrect Blender audio-device enum; zero frames were rendered. That failure
was preserved, the enum corrected, and no completed frames were rerendered.

- OptiX frame rendering: **5.4399 s**; software encoding: **0.1603 s**; whole
  Blender process: **6.2640 s**. Clip playback rate 24 fps is not render throughput:
  this fixture rendered about 4.41 frames/s and does not establish real-time 24 fps.
- Source video and PCM each span exactly 1 s. Container raw track duration is
  video 1.000 s, AAC 1.023979 s; AAC includes priming/padding. After edit-list trimming,
  presentation metadata is video 1.000 s, audio 1.002 s, movie 1.003 s. These metadata
  observations are not decoded sample-alignment, perceptual quality or lip-sync
  measurements.
- A CPU-only replay of those exact generated artifacts through the Arc adapter
  emitted 48 co-timed chunks and 96,000 PCM bytes with mocked synthetic authorization.
  It did not rerender the scene or establish real Google login/consent.
- Eighteen adapter tests cover scope/revocation, exact timeline, tampering, forged
  handles, bounded retention, watchdog cancellation and surviving process groups.
  Mock signatures in unit tests are not GPU or codec evidence. All 142 isolated
  unittest cases passed; the targeted adapter/private-media pytest run passed
  25 cases and 7 subtests (overlapping checks). The first combined test attempt
  used a base interpreter without pytest; the configured test environment resolved
  that dependency issue, with its original failure log retained.

`optix-av-evidence-20261205.json` records the sanitized source/artifact hashes and
measurements. Private execution receipts and the pre-device failure remain local.
Live latency under model contention, NVENC/AFX compatibility, actual capture,
real-time scheduling, listening/decoded synchronization and production transport
remain unverified. Rollback is to keep the adapter disabled; no live config was
changed. Existing source, memories and services are preserved.

## Watchdog-start failure correction

Follow-up review found that watchdog construction/start could fail after Blender
launched but before entering the cleanup handler. All fallible timer setup now
runs inside that handler. Both constructor failure and thread-start failure stop
the launched process group; unconfirmed cleanup quarantines the adapter and
releases its reservation as unknown. An unstarted thread is not joined. Regression
checks cover both startup failures and the reservation certainty reported after
cleanup. No synthetic GPU render or frozen model study was rerun for this fix.
