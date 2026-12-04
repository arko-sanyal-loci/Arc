#!/usr/bin/env python3
"""Optional Chromium shell: ChatGPT above ArcBus with its local terminal panel."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--software-rendering',action='store_true',help='Opt into software rendering when GPU initialization fails')
    args = parser.parse_args()
    if args.software_rendering:
        # This fallback is explicit; GPU acceleration stays at Qt defaults otherwise.
        os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS','') + ' --disable-gpu'
    try:
        from PySide6.QtCore import Qt, QUrl
        from PySide6.QtWidgets import QApplication,QMainWindow,QSplitter,QToolBar,QLabel
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEngineProfile,QWebEnginePage
    except ImportError:
        parser.exit(1,'Optional Chromium shell needs PySide6 + QtWebEngine. Install requirements-desktop.txt in a virtual environment, or use app.py in your browser.\n')
    root = Path(__file__).resolve().parent
    url = f'http://127.0.0.1:{args.port}'
    owned = None
    try:
        try:
            with urllib.request.urlopen(url+'/health',timeout=1) as response:
                import json
                if json.load(response).get('app') != 'ArcBus': raise RuntimeError('Port is used by another app')
        except OSError:
            owned = subprocess.Popen([sys.executable,str(root/'app.py'),'--port',str(args.port),'--terminal'])
            for _ in range(30):
                if owned.poll() is not None: raise RuntimeError('ArcBus server could not start')
                try:
                    with urllib.request.urlopen(url+'/health',timeout=.3) as r:
                        if r.status == 200: break
                except OSError: time.sleep(.1)
            else: raise RuntimeError('ArcBus server did not become ready')
        app = QApplication(sys.argv[:1])
        app.setApplicationName('ArcBus · Coordination workspace')
        window = QMainWindow(); window.setWindowTitle('ArcBus · ChatGPT + shared workspace')
        split = QSplitter(Qt.Orientation.Vertical)
        profile_dir = root/'.data/chromium'
        profile_dir.mkdir(parents=True,exist_ok=True,mode=0o700)
        profile = QWebEngineProfile('ArcBus',window)
        profile.setPersistentStoragePath(str(profile_dir))
        profile.setCachePath(str(profile_dir/'cache'))
        chat = QWebEngineView(); chat.setPage(QWebEnginePage(profile,chat)); chat.setUrl(QUrl('https://chatgpt.com/'))
        workspace = QWebEngineView(); workspace.setUrl(QUrl(url))
        split.addWidget(chat); split.addWidget(workspace); split.setSizes([650,420]); window.setCentralWidget(split)
        toolbar = QToolBar('ArcBus navigation'); window.addToolBar(toolbar)
        toolbar.addAction('Back',chat.back); toolbar.addAction('Reload ChatGPT',chat.reload)
        toolbar.addAction('Chromium GPU diagnostics',lambda: chat.setUrl(QUrl('chrome://gpu')))
        toolbar.addAction('ChatGPT',lambda:chat.setUrl(QUrl('https://chatgpt.com/')))
        toolbar.addWidget(QLabel('  Software rendering selected' if args.software_rendering else '  GPU mode: runtime verification required'))
        window.resize(1440,1000); window.show()
        return app.exec()
    finally:
        if owned:
            owned.terminate()
            try: owned.wait(timeout=4)
            except subprocess.TimeoutExpired: owned.kill(); owned.wait()

if __name__ == '__main__': sys.exit(main())
