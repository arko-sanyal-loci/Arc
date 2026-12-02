#!/usr/bin/python3
"""Repair only the verified stale root-owned Remmina agent socket."""
import datetime
import errno
import os
from pathlib import Path
import socket
import stat
import subprocess

unit = 'snap.remmina.ssh-agent.service'
path = Path('/var/snap/remmina/7392/ssh-agent.socket')
if os.geteuid() != 0:
    raise SystemExit('Administrator authentication is required.')
state = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState', '--value'], text=True).strip()
if state != 'failed':
    raise SystemExit('Service is no longer failed; no changes made.')
info = path.lstat()
if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0:
    raise SystemExit('Unexpected socket type or owner; no changes made.')
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
    client.settimeout(2)
    try:
        client.connect(str(path))
    except OSError as exc:
        if exc.errno != errno.ECONNREFUSED:
            raise SystemExit('Socket state is uncertain; no changes made.')
    else:
        raise SystemExit('Socket has a live listener; no changes made.')
if path.lstat().st_ino != info.st_ino:
    raise SystemExit('Socket changed during inspection; no changes made.')
backup = path.with_name(path.name + '.stale-' + datetime.datetime.now().strftime('%Y%m%dT%H%M%S%f'))
path.rename(backup)
print('Preserved stale socket as', backup)
subprocess.run(['systemctl', 'restart', unit], check=True)
subprocess.run(['systemctl', 'is-active', unit], check=True)
