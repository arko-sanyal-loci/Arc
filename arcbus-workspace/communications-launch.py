#!/usr/bin/env python3
"""Open the shell-disabled local communications server from a desktop launcher."""
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parent
URL='http://127.0.0.1:8767'

def healthy():
    try:
        with urllib.request.urlopen(URL+'/health',timeout=1) as response:
            return json.load(response).get('app')=='ArcBus'
    except Exception:
        return False

if not healthy():
    data=ROOT/'.data';data.mkdir(exist_ok=True,mode=0o700)
    with (data/'communications-server.log').open('ab') as log:
        process=subprocess.Popen([sys.executable,'-B',str(ROOT/'app.py'),'--port','8767'],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(30):
        if healthy(): break
        if process.poll() is not None: break
        time.sleep(.1)
    if not healthy():
        raise SystemExit('Arc Communications could not start; see .data/communications-server.log')
webbrowser.open(URL+'/communications',new=1)
