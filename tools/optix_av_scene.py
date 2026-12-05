"""Trusted synthetic OptiX video + generated audio, run inside Blender 4.5.

Example (use an approved official Blender binary):
  blender --background --factory-startup --disable-autoexec -noaudio \
    --python tools/optix_av_scene.py -- --output /new/private/output-directory

There are no external asset, blend-file, Python-script, model or capture inputs.
The caller must admit GPU resources and impose a <=90-second process timeout.
"""
from __future__ import annotations

import argparse
from array import array
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import time
import wave

import bpy
from mathutils import Vector

FRAMES = 24
FPS = 24
WIDTH = 320
HEIGHT = 180
SAMPLES = 4
AUDIO_RATE = 48000
AUDIO_SAMPLES = 48000
DEVICE_NAME = "NVIDIA GeForce RTX 5060 Ti"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def synthesize_audio(path):
    """One second of quiet generated PCM; opens no playback/capture device."""
    samples = array("h")
    fade = 480  # 10 ms linear fade at each end.
    for index in range(AUDIO_SAMPLES):
        envelope = min(1.0, index / fade, (AUDIO_SAMPLES - 1 - index) / fade)
        value = .08 * envelope * math.sin(2 * math.pi * 440 * index / AUDIO_RATE)
        samples.append(round(value * 32767))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(AUDIO_RATE)
        handle.writeframes(samples.tobytes())
    return {"file": path.name, "path": path.name, "sha256": sha256(path), "samples": AUDIO_SAMPLES,
            "rate_hz": AUDIO_RATE, "channels": 1, "pcm_bits": 16,
            "frequency_hz": 440, "amplitude_peak_fraction": .08,
            "fade_samples_each_end": fade, "synthetic": True,
            "origin": "Python sine synthesis; no microphone, audio device or source recording"}


def select_optix():
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for device in prefs.devices:
        device.use = False
    matches = [device for device in prefs.devices
               if device.type == "OPTIX" and device.name == DEVICE_NAME]
    if len(matches) != 1:
        raise RuntimeError("Exact RTX 5060 Ti OptiX device unavailable; CPU fallback forbidden")
    matches[0].use = True
    devices = [{"name": d.name, "type": d.type, "enabled": bool(d.use)} for d in prefs.devices]
    assert not any(d["enabled"] and d["type"] == "CPU" for d in devices)
    return {"backend": "OPTIX", "selected_device": matches[0].name,
            "selected_device_id": matches[0].id, "devices": devices,
            "cpu_cycles_rendering_enabled": False}


def build_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    scene.name = "Arc original synthetic motion"
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 2
    scene.cycles.time_limit = 2
    scene.render.resolution_x = WIDTH
    scene.render.resolution_y = HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.fps_base = 1
    scene.frame_start = 1
    scene.frame_end = FRAMES
    scene.render.image_settings.file_format = "PNG"
    scene.world.color = (.05, .07, .05)

    def material(name, color):
        result = bpy.data.materials.new(name)
        result.diffuse_color = (*color, 1)
        result.use_nodes = True
        result.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
        return result

    forest = material("Billoforest synthetic stage", (.01, .025, .015))
    lime = material("Original synthetic lime primitive", (.56, .87, .20))
    mint = material("Original synthetic mint ring", (.28, .66, .44))
    bpy.ops.mesh.primitive_plane_add(size=200)
    bpy.context.object.data.materials.append(forest)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(-1.25, 0, .55))
    moving = bpy.context.object
    moving.name = "Original moving cube / no recovered asset"
    moving.data.materials.append(lime)
    bevel = moving.modifiers.new("Soft edges", "BEVEL")
    bevel.width = .1
    bevel.segments = 3
    moving.rotation_euler = (0, 0, -.5)
    moving.keyframe_insert("location", frame=1)
    moving.keyframe_insert("rotation_euler", frame=1)
    moving.location = (1.25, 0, .55)
    moving.rotation_euler = (.25, .1, 1.2)
    moving.keyframe_insert("location", frame=FRAMES)
    moving.keyframe_insert("rotation_euler", frame=FRAMES)
    bpy.ops.mesh.primitive_torus_add(major_radius=1.4, minor_radius=.08,
                                  location=(0, 1.1, 1.2), rotation=(math.pi/2, 0, 0))
    bpy.context.object.data.materials.append(mint)
    bpy.ops.object.camera_add(location=(5.5, -8.5, 4.0))
    camera = bpy.context.object
    camera.rotation_euler = (Vector((0, 0, .7)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = 48
    scene.camera = camera
    bpy.context.view_layer.update()
    curve = bpy.data.curves.new("Synthetic truth label", "FONT")
    curve.body = "ARC / SYNTHETIC AV"
    curve.size = .12
    label = bpy.data.objects.new("Original synthetic scene label", curve)
    bpy.context.collection.objects.link(label)
    label.location = camera.matrix_world @ Vector((-1.65, .75, -5))
    label.rotation_euler = camera.rotation_euler
    label.data.materials.append(lime)
    bpy.ops.object.light_add(type="AREA", location=(0, -3, 7))
    bpy.context.object.data.energy = 1600
    bpy.context.object.data.shape = "DISK"
    bpy.context.object.data.size = 5
    return scene


def encode_video(output, frames, audio):
    """Software VSE/FFmpeg encoding from this script's generated files only."""
    scene = bpy.data.scenes.new("Arc synthetic CPU VSE encode")
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = WIDTH
    scene.render.resolution_y = HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.fps_base = 1
    scene.frame_start = 1
    scene.frame_end = FRAMES
    scene.render.use_sequencer = True
    scene.render.use_compositing = False
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "MEDIUM"
    scene.render.ffmpeg.audio_codec = "AAC"
    scene.render.ffmpeg.audio_bitrate = 128
    scene.render.ffmpeg.audio_mixrate = AUDIO_RATE
    scene.render.ffmpeg.audio_channels = "MONO"
    scene.render.filepath = str(output / "arc-synthetic-optix-av.mp4")
    editor = scene.sequence_editor_create()
    # Blender 4.5 uses editor.strips (not the removed sequences collection).
    image = editor.strips.new_image("Trusted generated frames", str(frames[0]), channel=1, frame_start=1)
    for path in frames[1:]:
        image.elements.append(path.name)
    image.frame_final_duration = FRAMES
    editor.strips.new_sound("Generated 440 Hz fade only", str(audio), channel=2, frame_start=1)
    started = time.monotonic()
    bpy.ops.render.render(animation=True, scene=scene.name)
    path = output / "arc-synthetic-optix-av.mp4"
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError("Blender VSE did not produce the expected MP4")
    return {"file": path.name, "path": path.name, "sha256": sha256(path), "bytes": path.stat().st_size,
            "wall_seconds": time.monotonic() - started,
            "video_encoder": "Blender built-in FFmpeg H264 software encoding",
            "audio_encoder": "Blender built-in FFmpeg AAC mono",
            "encoding_gpu_acceleration_claim": False,
            "tracks": inspect_mp4(path)}


def inspect_mp4(path):
    """Bounded generated-container metadata check; not an external decoder."""
    data = path.read_bytes()
    if len(data) > 16 * 1024 * 1024:
        raise ValueError("Synthetic MP4 exceeds fixed bounded container size")

    def boxes(start, end):
        cursor = start
        while cursor + 8 <= end:
            size, kind = struct.unpack_from(">I4s", data, cursor)
            header = 8
            if size == 1:
                if cursor + 16 > end:
                    raise ValueError("Truncated extended MP4 box")
                size = struct.unpack_from(">Q", data, cursor + 8)[0]
                header = 16
            elif size == 0:
                size = end - cursor
            if size < header or cursor + size > end:
                raise ValueError("Invalid MP4 box extent")
            yield kind, cursor + header, cursor + size
            cursor += size

    def children(start, end, kind):
        return [(a, b) for name, a, b in boxes(start, end) if name == kind]

    tracks = []
    for moov_start, moov_end in children(0, len(data), b"moov"):
        for track_start, track_end in children(moov_start, moov_end, b"trak"):
            for mdia_start, mdia_end in children(track_start, track_end, b"mdia"):
                hdlr_start, _ = children(mdia_start, mdia_end, b"hdlr")[0]
                handler = data[hdlr_start + 8:hdlr_start + 12].decode("ascii")
                mdhd_start, _ = children(mdia_start, mdia_end, b"mdhd")[0]
                version = data[mdhd_start]
                offset = mdhd_start + (20 if version == 1 else 12)
                timescale = struct.unpack_from(">I", data, offset)[0]
                duration = struct.unpack_from(">Q" if version == 1 else ">I", data, offset + 4)[0]
                minf_start, minf_end = children(mdia_start, mdia_end, b"minf")[0]
                stbl_start, stbl_end = children(minf_start, minf_end, b"stbl")[0]
                stsd_start, _ = children(stbl_start, stbl_end, b"stsd")[0]
                codec = data[stsd_start + 12:stsd_start + 16].decode("ascii")
                stsz_start, _ = children(stbl_start, stbl_end, b"stsz")[0]
                sample_count = struct.unpack_from(">I", data, stsz_start + 8)[0]
                tracks.append({"handler": handler, "codec_sample_entry": codec,
                               "timescale": timescale, "duration_ticks": duration,
                               "duration_seconds": duration / timescale,
                               "encoded_sample_count": sample_count})
    video = [track for track in tracks if track["handler"] == "vide"]
    audio = [track for track in tracks if track["handler"] == "soun"]
    if len(video) != 1 or len(audio) != 1 or video[0]["encoded_sample_count"] != FRAMES:
        raise RuntimeError("Generated MP4 lacks expected 24-frame video and audio tracks")
    if audio[0]["encoded_sample_count"] <= 0:
        raise RuntimeError("Generated MP4 contains no encoded audio samples")
    return tracks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    output = args.output.expanduser().absolute()
    if output.exists() or output.is_symlink():
        parser.error("output must be a fresh directory")
    output.mkdir(mode=0o700)  # Parent must already exist; no arbitrary tree creation.
    receipt = {"status": "preparing", "synthetic": True,
               "created_at_utc": datetime.now(timezone.utc).isoformat(),
               "blender_version": bpy.app.version_string,
               "source_sha256": sha256(__file__), "frames": [],
               "fps": FPS, "frame_count": FRAMES, "resolution": [WIDTH, HEIGHT],
               "width": WIDTH, "height": HEIGHT, "audio_sample_rate": AUDIO_RATE,
               "audio_samples": AUDIO_SAMPLES, "cpu_cycles_devices_enabled": False,
               "encoding_backend": "Blender FFmpeg software",
               "cycles_samples": SAMPLES, "capture_used": False,
               "external_assets_used": False, "models_used": False,
               "performance_speedup_claim": False}
    receipt_path = output / "render-receipt.json"
    try:
        # No SDL, sound playback or capture devices are opened. VSE mixes file audio offline.
        bpy.context.preferences.system.audio_device = "None"
        receipt["gpu"] = select_optix()
        receipt.update(backend="OPTIX", device=receipt["gpu"]["selected_device"])
        scene = build_scene()
        audio = output / "synthetic-440hz.wav"
        receipt["audio"] = synthesize_audio(audio)
        paths = []
        started = time.monotonic()
        for frame in range(1, FRAMES + 1):
            path = output / f"frame-{frame:04d}.png"
            scene.frame_set(frame)
            scene.render.filepath = str(path)
            frame_started = time.monotonic()
            bpy.ops.render.render(write_still=True, scene=scene.name)
            paths.append(path)
            receipt["frames"].append({"frame": frame, "file": path.name,
                "index": frame - 1, "pts_seconds": (frame - 1) / FPS, "path": path.name,
                "pts_numerator": frame - 1, "pts_denominator": FPS,
                "sha256": sha256(path), "bytes": path.stat().st_size,
                "wall_seconds": time.monotonic() - frame_started})
            receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
        receipt["render_wall_seconds"] = time.monotonic() - started
        receipt["status"] = "frames_complete_mux_pending"
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
        receipt["video"] = encode_video(output, paths, audio)
        receipt["output_mp4"] = receipt["video"]
        receipt["status"] = "completed_synthetic_optix_video_audio"
    except Exception as exc:
        receipt.update(status="failed", error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
