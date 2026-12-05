"""Optional synthetic OptiX A/V worker and timestamped stream adapter.

Disabled by default. Trusted server configuration supplies the binary, pinned
fixed scene script and a fresh operation-specific authorizer. No HTTP routes,
capture, private-media readers, model calls or ambient device access are added.
Binding labels are not authentication; the authorizer must verify live identity,
membership and current processing permission independently of request data.
"""
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import secrets
import stat
import subprocess
import tempfile
import threading
import time
import wave


class CompletionUnknown(RuntimeError):
    """Worker cleanup is unconfirmed; do not admit another job automatically."""


def _label(value):
    if (type(value) is not str or not 1 <= len(value.encode()) <= 256
            or any(ord(c) < 32 for c in value)):
        raise ValueError('bounded exact binding labels required')


@dataclass(frozen=True)
class AVBinding:
    issuer: str
    subject: str
    principal: str
    workspace: str
    consent_revision: str

    def __post_init__(self):
        for value in vars(self).values():
            _label(value)


@dataclass(frozen=True)
class AVRender:
    token: str
    binding: AVBinding
    directory: Path
    receipt_sha256: str


@dataclass(frozen=True)
class AVChunk:
    kind: str
    sequence: int
    pts: Fraction
    duration: Fraction
    payload: bytes
    source_sha256: str
    synthetic: bool = True


def _read(path, limit):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('bounded regular artifact required')
        data = os.read(fd, limit + 1)
        if len(data) != info.st_size:
            raise ValueError('artifact changed during read')
        return data
    finally:
        os.close(fd)


def _artifact(directory, row, limit):
    if type(row) is not dict or type(row.get('path')) is not str:
        raise ValueError('artifact metadata required')
    name = Path(row['path'])
    if name.is_absolute() or len(name.parts) != 1 or name.name in ('.', '..'):
        raise ValueError('artifact must be a direct job child')
    data = _read(directory / name, limit)
    if hashlib.sha256(data).hexdigest() != row.get('sha256'):
        raise ValueError('artifact hash changed')
    return data


def _group_alive(process):
    try:
        os.killpg(process.pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError as exc:
        raise CompletionUnknown('worker group liveness unavailable') from exc


def _stop(process):
    """Confirm the entire fresh worker group is empty, not only its leader."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if _group_alive(process):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            except OSError as exc:
                raise CompletionUnknown('worker group signal failed') from exc
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        deadline = time.monotonic() + 1
        while _group_alive(process) and time.monotonic() < deadline:
            time.sleep(.02)
        if not _group_alive(process):
            return
    raise CompletionUnknown('OptiX worker group termination not confirmed')


def _run(command, directory, check, timeout):
    # No inherited Python injection, display/audio session or paid/cloud fallback.
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'LD_LIBRARY_PATH') if k in os.environ}
    env['PYTHONNOUSERSITE'] = '1'
    deadline = time.monotonic() + timeout
    expired = threading.Event()
    cleanup_errors = []
    def watchdog():
        expired.set()
        try:
            _stop(process)
        except BaseException as exc:
            cleanup_errors.append(exc)
    process = subprocess.Popen(command, cwd=directory, env=env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    timer = None
    try:
        # Every fallible post-spawn setup step must be covered by group cleanup.
        # A thread allocation/start failure must not leave Blender running.
        timer = threading.Timer(max(0, deadline - time.monotonic()), watchdog)
        timer.daemon = True
        timer.start()
        while process.poll() is None:
            check()
            if expired.is_set() or time.monotonic() >= deadline:
                raise TimeoutError('bounded OptiX render timed out')
            time.sleep(.05)
        _stop(process)  # An exited leader may still have live descendants.
        if expired.is_set():
            raise TimeoutError('bounded OptiX render timed out')
        if process.returncode != 0:
            raise RuntimeError('OptiX worker failed; inspect retained job artifacts')
        check()
    except BaseException:
        _stop(process)
        raise
    finally:
        if timer is not None:
            timer.cancel()
            # Joining an unstarted thread itself raises RuntimeError. ident also
            # covers a thread that completed while start() was returning.
            if timer.ident is not None:
                timer.join(timeout=3)
        if (timer is not None and timer.is_alive()) or cleanup_errors:
            raise CompletionUnknown('deadline cleanup could not be confirmed')


class OptixAVPipeline:
    """Pull-based synthetic A/V adapter, not a live camera/WebRTC service.

    authorize(credential, workspace, operation) must return a fresh AVBinding or
    raise. It is a trusted server dependency, never a client flag/profile label.
    worker/admit are also trusted dependencies; tests may supply mocks. Production
    admission needs a shared device broker, not just a free-memory observation.
    Authorizers/admission callbacks must be bounded and nonblocking; the independent
    worker watchdog stops the process even if a polling callback stalls, but cannot
    force a blocked Python callback to return. Device reservations remain held.
    External consent revocation is not atomic with GPU work or an already returned
    chunk. Same-UID code, the Blender binary and server callbacks remain trusted.
    """
    OPERATION = 'render-synthetic-av'

    def __init__(self, *, blender, script, script_sha256, root, authorize,
                 admit, enabled=False, worker=_run):
        if type(enabled) is not bool or not all(callable(x) for x in (authorize, admit, worker)):
            raise TypeError('explicit configuration and trusted callbacks required')
        self.blender, self.script, self.root = Path(blender), Path(script), Path(root)
        self.script_sha256 = script_sha256
        self.authorize, self.admit, self.enabled, self.worker = authorize, admit, enabled, worker
        self.quarantined = False
        self._issued = {}

    def _check(self, credential, workspace, expected=None):
        value = self.authorize(credential, workspace, self.OPERATION)
        if type(value) is not AVBinding or value.workspace != workspace:
            raise PermissionError('verified exact operation binding required')
        if expected is not None and value != expected:
            raise PermissionError('A/V identity or current consent changed')
        return value

    def render(self, credential, workspace):
        if not self.enabled or self.quarantined:
            raise RuntimeError('OptiX A/V disabled or completion unknown')
        binding = self._check(credential, workspace)
        if len(self._issued) >= 4:
            raise RuntimeError('release an old render before admitting more retained results')
        if (not self.blender.is_absolute() or self.blender.is_symlink()
                or not self.blender.is_file()):
            raise ValueError('trusted absolute Blender binary required')
        info = self.root.lstat()
        if (not self.root.is_absolute() or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError('existing owner-private job root required')
        source = _read(self.script, 131072)
        if hashlib.sha256(source).hexdigest() != self.script_sha256:
            raise ValueError('fixed scene script hash mismatch')
        # Admission must return a cleanup/release function. The broker owns the
        # actual device reservation and must quarantine ambiguous completions.
        release = self.admit()
        if not callable(release):
            raise RuntimeError('device reservation unavailable')
        try:
            self._check(credential, workspace, binding)
            directory = Path(tempfile.mkdtemp(prefix='optix-av-', dir=self.root))
            pinned = directory / 'scene.py'
            with pinned.open('xb') as handle:
                handle.write(source)
            pinned.chmod(0o600)
            output = directory / 'output'
            command = [str(self.blender), '--background', '--factory-startup',
                       '--disable-autoexec', '-noaudio', '--python-exit-code', '1', '--python', str(pinned),
                       '--', '--output', str(output)]
            self.worker(command, directory,
                        lambda: self._check(credential, workspace, binding), 90)
            self._check(credential, workspace, binding)
            raw, receipt = self._receipt(output)
            if receipt.get('source_sha256') != self.script_sha256:
                raise ValueError('rendered scene source mismatch')
            movie = _artifact(output, receipt['output_mp4'], 20971520)
            if movie[4:8] != b'ftyp':
                raise ValueError('MP4 container required')
            self._check(credential, workspace, binding)
            result = AVRender(secrets.token_hex(16), binding, output, hashlib.sha256(raw).hexdigest())
            if len(self._issued) >= 4:
                raise RuntimeError('release an old render before admitting more retained results')
            self._issued[result.token] = result
            return result
        except CompletionUnknown:
            self.quarantined = True
            raise
        finally:
            # Release receives completion certainty, never a caller's guess.
            try:
                release(not self.quarantined)
            except Exception as exc:
                self.quarantined = True
                raise CompletionUnknown('device reservation release failed') from exc

    @staticmethod
    def _receipt(directory):
        raw = _read(directory / 'render-receipt.json', 1048576)
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('duplicate receipt key')
                result[key] = value
            return result
        def finite_float(value):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError('nonfinite receipt number')
            return number
        receipt = json.loads(raw, object_pairs_hook=unique, parse_float=finite_float,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite receipt')))
        if type(receipt) is not dict:
            raise ValueError('receipt object required')
        exact = {'synthetic': True, 'backend': 'OPTIX', 'cpu_cycles_devices_enabled': False,
                 'frame_count': 24, 'fps': 24, 'width': 320, 'height': 180,
                 'audio_sample_rate': 48000, 'audio_samples': 48000,
                 'device': 'NVIDIA GeForce RTX 5060 Ti',
                 'encoding_backend': 'Blender FFmpeg software'}
        for key, value in exact.items():
            if type(receipt.get(key)) is not type(value) or receipt[key] != value:
                raise ValueError('unexpected synthetic render contract')
        if type(receipt.get('frames')) is not list or len(receipt['frames']) != 24:
            raise ValueError('exact frame manifest required')
        return raw, receipt

    def chunks(self, rendered, credential, workspace):
        """Yield co-timed video PNG and PCM s16le chunks after render completion.

        This buffers a completed one-second clip, not real-time rendering. Pull
        iteration supplies backpressure. No private media, cache or queue is read.
        """
        if not self.enabled or self.quarantined:
            raise RuntimeError('OptiX A/V disabled or completion unknown')
        if type(rendered) is not AVRender or self._issued.get(rendered.token) is not rendered:
            raise TypeError('pipeline-issued render result required')
        self._check(credential, workspace, rendered.binding)
        raw, receipt = self._receipt(rendered.directory)
        if hashlib.sha256(raw).hexdigest() != rendered.receipt_sha256:
            raise ValueError('render receipt changed')
        audio = _artifact(rendered.directory, receipt['audio'], 200000)
        import io
        with wave.open(io.BytesIO(audio), 'rb') as reader:
            if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes()) != (1, 2, 48000, 48000):
                raise ValueError('exact synthetic PCM format required')
            pcm = reader.readframes(48000)
        if len(pcm) != 96000:
            raise ValueError('truncated PCM')
        for index, frame in enumerate(receipt['frames']):
            if self._issued.get(rendered.token) is not rendered:
                raise PermissionError('render handle released')
            self._check(credential, workspace, rendered.binding)
            if type(frame.get('index')) is not int or frame['index'] != index:
                raise ValueError('frame sequence changed')
            image = _artifact(rendered.directory, frame, 2097152)
            if (not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image) < 24
                    or int.from_bytes(image[16:20], 'big') != 320
                    or int.from_bytes(image[20:24], 'big') != 180):
                raise ValueError('PNG frame required')
            self._check(credential, workspace, rendered.binding)
            if self._issued.get(rendered.token) is not rendered:
                raise PermissionError('render handle released')
            yield AVChunk('video/png', index, Fraction(index, 24), Fraction(1, 24),
                          image, frame['sha256'])
            self._check(credential, workspace, rendered.binding)
            if self._issued.get(rendered.token) is not rendered:
                raise PermissionError('render handle released')
            yield AVChunk('audio/pcm-s16le', index, Fraction(index, 24), Fraction(1, 24),
                          pcm[index * 4000:(index + 1) * 4000], receipt['audio']['sha256'])

    def forget_result(self, rendered):
        """Release this adapter's handle; retained artifacts are not deleted."""
        if type(rendered) is not AVRender or self._issued.get(rendered.token) is not rendered:
            raise TypeError('pipeline-issued render result required')
        del self._issued[rendered.token]
