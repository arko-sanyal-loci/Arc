"""Synthetic adapter contract tests; fake worker artifacts are not GPU evidence."""
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave
from unittest.mock import patch

from core.optix_av import AVBinding, AVRender, CompletionUnknown, OptixAVPipeline, _run, _stop


class OptixAVTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.script = self.root / 'fixed.py'
        self.script.write_text('# trusted synthetic test fixture\n')
        self.binary = self.root / 'blender'
        self.binary.write_text('test binary path; never executed\n')
        self.binding = AVBinding('issuer', 'subject', 'principal', 'workspace', 'consent-1')
        self.current = self.binding
        self.releases = []
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def authorize(self, token, workspace, operation):
        self.assertEqual((token, workspace, operation), ('credential', 'workspace', 'render-synthetic-av'))
        if self.current is None:
            raise PermissionError('revoked')
        return self.current

    def worker(self, command, directory, check, timeout):
        self.calls.append(command)
        self.assertEqual(timeout, 90)
        self.assertIn('--disable-autoexec', command)
        self.assertIn('-noaudio', command)
        check()
        output = Path(command[-1]);output.mkdir(mode=0o700)
        def artifact(name, data):
            (output / name).write_bytes(data)
            return {'path': name, 'sha256': hashlib.sha256(data).hexdigest()}
        # Minimal signatures exercise framing/hash guards, not media decoders.
        image = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + struct.pack('>II', 320, 180)
        frames = [dict(artifact(f'frame-{i:04}.png', image + bytes([i])),
                       index=i, pts_seconds=i/24) for i in range(24)]
        audio_path = output / 'synthetic.wav'
        with wave.open(str(audio_path), 'wb') as w:
            w.setparams((1, 2, 48000, 48000, 'NONE', 'not compressed'))
            w.writeframes(b'\0' * 96000)
        audio = {'path': audio_path.name, 'sha256': hashlib.sha256(audio_path.read_bytes()).hexdigest()}
        receipt = dict(synthetic=True, backend='OPTIX', cpu_cycles_devices_enabled=False,
                       source_sha256=hashlib.sha256(self.script.read_bytes()).hexdigest(),
                       device='NVIDIA GeForce RTX 5060 Ti', encoding_backend='Blender FFmpeg software',
                       frame_count=24, fps=24, width=320, height=180,
                       audio_sample_rate=48000, audio_samples=48000, frames=frames,
                       audio=audio, output_mp4=artifact('test.mp4', b'\x00\x00\x00\x18ftyp' + b'fixture'))
        (output / 'render-receipt.json').write_text(json.dumps(receipt))

    def pipeline(self, **changes):
        options = dict(blender=self.binary, script=self.script,
                       script_sha256=hashlib.sha256(self.script.read_bytes()).hexdigest(),
                       root=self.root, authorize=self.authorize,
                       admit=lambda: lambda known: self.releases.append(known),
                       enabled=True, worker=self.worker)
        options.update(changes)
        return OptixAVPipeline(**options)

    def test_disabled_by_default_and_denial_precedes_worker(self):
        p = self.pipeline(enabled=False)
        with self.assertRaises(RuntimeError):p.render('credential', 'workspace')
        self.current = None
        with self.assertRaises(PermissionError):self.pipeline().render('credential', 'workspace')
        self.assertEqual(self.calls, [])
        self.assertEqual(self.releases, [])

    def test_source_pin_and_root_permissions_before_admission(self):
        with self.assertRaises(ValueError):self.pipeline(script_sha256='0'*64).render('credential', 'workspace')
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):self.pipeline().render('credential', 'workspace')
        self.assertEqual(self.releases, [])

    def test_audio_video_have_exact_shared_timeline_and_backpressure(self):
        p = self.pipeline();result = p.render('credential', 'workspace')
        chunks = list(p.chunks(result, 'credential', 'workspace'))
        self.assertEqual(len(chunks), 48)
        for i in range(24):
            video, audio = chunks[2*i:2*i+2]
            self.assertEqual((video.kind, audio.kind), ('video/png', 'audio/pcm-s16le'))
            self.assertEqual(video.pts, Fraction(i, 24));self.assertEqual(audio.pts, video.pts)
            self.assertEqual(video.duration, Fraction(1, 24));self.assertEqual(len(audio.payload), 4000)
        self.assertEqual(sum(x.duration for x in chunks if x.kind.startswith('audio')), 1)
        self.assertEqual(self.releases, [True])

    def test_binding_or_consent_change_between_video_and_audio_stops_stream(self):
        for field in ('issuer', 'subject', 'principal', 'workspace', 'consent_revision'):
            with self.subTest(field=field):
                self.current = self.binding;p = self.pipeline();r = p.render('credential', 'workspace')
                stream = p.chunks(r, 'credential', 'workspace');next(stream)
                self.current = replace(self.binding, **{field: 'changed'})
                with self.assertRaises(PermissionError):next(stream)

    def test_revocation_during_worker_releases_only_completed_work(self):
        def worker(*args):
            self.current = None;args[2]()
        with self.assertRaises(PermissionError):self.pipeline(worker=worker).render('credential', 'workspace')
        self.assertEqual(self.releases, [True])  # Mock worker did not start a process.

    def test_unknown_completion_quarantines_and_never_releases_as_known(self):
        def unknown(*args):raise CompletionUnknown('mock uncertain cleanup')
        p = self.pipeline(worker=unknown)
        with self.assertRaises(CompletionUnknown):p.render('credential', 'workspace')
        self.assertTrue(p.quarantined);self.assertEqual(self.releases, [False])
        with self.assertRaises(RuntimeError):p.render('credential', 'workspace')

    def test_worker_failure_keeps_artifacts_and_does_not_return_result(self):
        def fail(*args):raise RuntimeError('mock completed failed worker')
        p = self.pipeline(worker=fail)
        with self.assertRaises(RuntimeError):p.render('credential', 'workspace')
        self.assertTrue(list(self.root.glob('optix-av-*')))
        self.assertEqual(self.releases, [True])

    def test_forged_result_handle_cannot_select_another_directory(self):
        p = self.pipeline();r = p.render('credential', 'workspace')
        forged = AVRender(r.token, r.binding, r.directory, r.receipt_sha256)
        with self.assertRaises(TypeError):list(p.chunks(forged, 'credential', 'workspace'))

    def test_tampered_receipt_or_frame_fails_closed(self):
        p = self.pipeline();r = p.render('credential', 'workspace')
        path = r.directory/'frame-0000.png';path.write_bytes(b'changed')
        with self.assertRaises(ValueError):list(p.chunks(r, 'credential', 'workspace'))
        (r.directory/'render-receipt.json').write_text('{}')
        with self.assertRaises(ValueError):list(p.chunks(r, 'credential', 'workspace'))

    def test_symlink_and_parent_paths_rejected(self):
        original = self.script.read_text();self.script.unlink();self.script.symlink_to(self.binary)
        with self.assertRaises(OSError):self.pipeline().render('credential', 'workspace')
        self.script.unlink();self.script.write_text(original)
        def escape(*args):
            self.worker(*args);path=Path(args[0][-1])/'render-receipt.json';r=json.loads(path.read_text())
            r['output_mp4']['path']='../secret';path.write_text(json.dumps(r))
        with self.assertRaises(ValueError):self.pipeline(worker=escape).render('credential', 'workspace')

    def test_retained_handles_bounded_and_forget_does_not_delete(self):
        p = self.pipeline();rows=[p.render('credential','workspace') for _ in range(4)]
        with self.assertRaises(RuntimeError):p.render('credential','workspace')
        p.forget_result(rows[0]);self.assertTrue(rows[0].directory.exists())
        with self.assertRaises(TypeError):list(p.chunks(rows[0],'credential','workspace'))
        p.render('credential','workspace')

    def test_forget_stops_an_already_open_iterator(self):
        p=self.pipeline();r=p.render('credential','workspace')
        chunks=p.chunks(r,'credential','workspace');next(chunks);p.forget_result(r)
        with self.assertRaises(PermissionError):next(chunks)

    def test_failed_broker_release_quarantines(self):
        def release(_):raise RuntimeError('broker unavailable')
        p=self.pipeline(admit=lambda:release)
        with self.assertRaises(CompletionUnknown):p.render('credential','workspace')
        self.assertTrue(p.quarantined)

    def test_actual_process_wrapper_cancels_only_its_worker_group(self):
        class Process:
            pid=12345;returncode=None
            def poll(self):return None
            def wait(self,timeout):self.returncode=-15
        def revoked():raise PermissionError('revoked')
        alive=[True]
        def signal_group(pid,sig):
            if not alive[0]:raise ProcessLookupError()
            if sig==15:alive[0]=False
        with patch('core.optix_av.subprocess.Popen',return_value=Process()), patch('core.optix_av.os.killpg',side_effect=signal_group) as kill:
            with self.assertRaises(PermissionError):_run(['trusted'],self.root,revoked,90)
            self.assertEqual([c.args for c in kill.call_args_list if c.args[1]!=0],[(12345,15)])

    def test_reaped_leader_does_not_hide_surviving_group(self):
        class Process:
            pid=12345
            def wait(self,timeout):return 0
        alive=[True];tick=[0]
        def signal_group(pid,sig):
            if not alive[0]:raise ProcessLookupError()
            if sig==9:alive[0]=False
        def clock():tick[0]+=2;return tick[0]
        with patch('core.optix_av.os.killpg',side_effect=signal_group) as kill, patch('core.optix_av.time.monotonic',side_effect=clock):
            _stop(Process())
            self.assertIn((12345,9),[c.args for c in kill.call_args_list])

    def test_independent_watchdog_stops_worker_despite_slow_poll_callback(self):
        import time
        def slow_check():time.sleep(.15)
        with self.assertRaises(TimeoutError):
            _run([sys.executable,'-c','import time; time.sleep(30)'],self.root,slow_check,.05)

    def test_watchdog_constructor_failure_cleans_up_launched_worker(self):
        process=object()
        with patch('core.optix_av.subprocess.Popen',return_value=process), \
                patch('core.optix_av.threading.Timer',side_effect=RuntimeError('allocation failed')), \
                patch('core.optix_av._stop') as stop:
            with self.assertRaisesRegex(RuntimeError,'allocation failed'):
                _run(['trusted'],self.root,lambda:None,90)
            stop.assert_called_once_with(process)

    def test_watchdog_start_failure_cleanup_controls_reservation_certainty(self):
        class Timer:
            ident=None
            def __init__(self,*args):pass
            def start(self):raise RuntimeError('cannot start new thread')
            def cancel(self):pass
            def is_alive(self):return False
        for uncertain in (False,True):
            with self.subTest(uncertain=uncertain):
                self.releases.clear();p=self.pipeline(worker=_run)
                with patch('core.optix_av.subprocess.Popen',return_value=object()), \
                        patch('core.optix_av.threading.Timer',Timer), \
                        patch('core.optix_av._stop',side_effect=CompletionUnknown('cleanup unknown') if uncertain else None) as stop:
                    expected=CompletionUnknown if uncertain else RuntimeError
                    with self.assertRaises(expected):p.render('credential','workspace')
                    stop.assert_called_once()
                self.assertEqual(self.releases,[not uncertain])
                self.assertEqual(p.quarantined,uncertain)


if __name__ == '__main__':unittest.main()
