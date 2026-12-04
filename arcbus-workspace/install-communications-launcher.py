#!/usr/bin/env python3
"""Install a relocatable per-user applications-menu launcher; no root needed."""
from pathlib import Path
import os
import sys

root=Path(__file__).resolve().parent
apps=Path(os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share')))/'applications'
apps.mkdir(parents=True,exist_ok=True)
def quoted(value):
    return '"'+str(value).replace('\\','\\\\').replace('"','\\"').replace('`','\\`').replace('$','\\$').replace('%','%%')+'"'
entry=apps/'arc-communications.desktop'
entry.write_text('[Desktop Entry]\nType=Application\nName=Arc Communications\n'
    'Comment=Shared local channels for people and connected agents\n'
    'Exec='+quoted(sys.executable)+' '+quoted(root/'communications-launch.py')+'\n'
    'Icon=system-users\nTerminal=false\nCategories=Network;Chat;\nStartupNotify=true\n')
entry.chmod(0o644)
print(entry)
