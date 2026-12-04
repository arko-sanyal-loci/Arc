import hashlib
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('verify_deb',Path(__file__).parents[1]/'packaging/linux/verify_deb.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class DebVerifierTests(unittest.TestCase):
    def fixture(self, files=None, script=False):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);root=Path(t.name);stage=root/'stage';(stage/'DEBIAN').mkdir(parents=True);(stage/'DEBIAN').chmod(0o755)
        (stage/'DEBIAN/control').write_text('Package: arc-test\nVersion: 0.0.1\nArchitecture: all\nMaintainer: Fixture <fixture@example.invalid>\nDescription: disposable verifier fixture\nX-Arc-Source-Commit: '+'a'*40+'\n')
        files=files or {'usr/share/arc/test.txt':b'public fixture'}
        for n,v in files.items():p=stage/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v)
        if script:(stage/'DEBIAN/postinst').write_text('#!/bin/sh\nexit 0\n');(stage/'DEBIAN/postinst').chmod(0o755)
        artifact=root/'fixture.deb';subprocess.run(['dpkg-deb','--root-owner-group','--build',str(stage),str(artifact)],check=True,capture_output=True)
        manifest={'package':'arc-test','version':'0.0.1','architecture':'all','source_commit':'a'*40,'sha256':m.digest(artifact.read_bytes()),'files':{n:m.digest(v) for n,v in files.items()}}
        return artifact,manifest
    def test_metadata_hash_and_contents(self):
        p,r=self.fixture();self.assertTrue(m.verify(p,r)['verified']);self.assertFalse(m.verify(p,r)['signature_verified'])
        for k,v in [('architecture','amd64'),('source_commit','b'*40),('sha256','0'*64)]:
            with self.assertRaises(m.Rejected):m.verify(p,dict(r,**{k:v}))
    def test_scripts_and_unlisted_payload(self):
        p,r=self.fixture(script=True)
        with self.assertRaises(m.Rejected):m.verify(p,r)
        p,r=self.fixture();r['files']['extra']='0'*64
        with self.assertRaises(m.Rejected):m.verify(p,r)
    def test_forbidden_even_when_allowlisted(self):
        for name in ('usr/share/arc/.env','usr/share/arc/a.sqlite','usr/share/arc/a.gguf','usr/share/arc/research/a.txt'):
            with self.subTest(name=name):
                p,r=self.fixture({name:b'fixture'})
                with self.assertRaises(m.Rejected):m.verify(p,r)
        p,r=self.fixture({'usr/share/arc/a.txt':b'-----BEGIN PRIVATE KEY-----'})
        with self.assertRaises(m.Rejected):m.verify(p,r)
