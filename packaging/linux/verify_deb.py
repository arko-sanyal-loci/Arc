#!/usr/bin/env python3
"""Inspect a future .deb without installing/executing its payload or scripts.

Manifest must come from a trusted release review, not from the .deb itself.
Hash equality proves consistency only, not publisher identity/signature.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile


class Rejected(ValueError):pass


def digest(data):return hashlib.sha256(data).hexdigest()


def members(data):
    result={}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for entry in archive:
            name=entry.name
            while name.startswith('./'):name=name[2:]
            if name in ('','.') and entry.isdir():continue
            path=PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or not name or name in result:
                raise Rejected('unsafe/duplicate archive path')
            if entry.isdir():continue
            if not entry.isfile() or entry.mode & 0o6000:
                raise Rejected('links/special files/privileged modes prohibited')
            if entry.size>32*1024*1024:raise Rejected('payload member too large')
            result[name]=archive.extractfile(entry).read()
    return result


def verify(package, manifest):
    required={'package','version','architecture','source_commit','sha256','files'}
    if type(manifest) is not dict or set(manifest)!=required:raise Rejected('invalid manifest fields')
    if not re.fullmatch('[0-9a-f]{40}',manifest['source_commit']):raise Rejected('full source commit required')
    if manifest['architecture'] not in ('all','amd64','arm64'):raise Rejected('unsupported architecture')
    if type(manifest['files']) is not dict or not manifest['files']:raise Rejected('explicit payload allowlist required')
    raw=Path(package).read_bytes()
    if len(raw)>128*1024*1024 or digest(raw)!=manifest['sha256']:raise Rejected('artifact size/hash mismatch')
    def dpkg(*args):
        return subprocess.run(['dpkg-deb',*args,str(package)],check=True,capture_output=True,timeout=30).stdout
    # --fsys-tarfile / --ctrl-tarfile only decompress; never install/extract files.
    payload=members(dpkg('--fsys-tarfile'));control=members(dpkg('--ctrl-tarfile'))
    if set(control)-{'control','md5sums'}:raise Rejected('maintainer scripts or unsupported control files prohibited')
    fields={}
    for line in control.get('control',b'').decode().splitlines():
        if line.startswith((' ','\t')):continue
        key,sep,value=line.partition(':')
        if sep:
            if key in fields:raise Rejected('duplicate control field')
            fields[key]=value.strip()
    for field,key in [('Package','package'),('Version','version'),('Architecture','architecture'),('X-Arc-Source-Commit','source_commit')]:
        if fields.get(field)!=manifest[key]:raise Rejected('control metadata mismatch: '+field)
    if set(payload)!=set(manifest['files']):raise Rejected('payload differs from explicit allowlist')
    for name,content in payload.items():
        lowered=name.lower();parts=PurePosixPath(lowered).parts
        if (any(p in ('.git','.cache','__pycache__','node_modules','training','research') or p.startswith('.env') for p in parts)
                or lowered.endswith(('.db','.sqlite','.sqlite3','.gguf','.safetensors','.pem','.key','.zip','.tar','.gz'))):
            raise Rejected('forbidden data/cache/model/archive path')
        if any(marker in content for marker in (b'-----BEGIN PRIVATE KEY-----',b'-----BEGIN RSA PRIVATE KEY-----',b'-----BEGIN OPENSSH PRIVATE KEY-----',b'GOOGLE_CLIENT_SECRET=')):
            raise Rejected('credential marker in payload')
        if digest(content)!=manifest['files'][name]:raise Rejected('payload hash mismatch')
    return {'verified':True,'source_commit':manifest['source_commit'],'files':len(payload),'signature_verified':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path);parser.add_argument('manifest',type=Path)
    args=parser.parse_args();print(json.dumps(verify(args.package,json.loads(args.manifest.read_text()))))
