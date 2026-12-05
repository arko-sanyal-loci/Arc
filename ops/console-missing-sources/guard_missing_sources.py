"""Console-only reversible guards; never select or launch archived application code."""
import os,stat,subprocess,tempfile,json
from pathlib import Path

if os.uname().nodename!='arko-loci-console':raise SystemExit('wrong host')
home=Path.home();units=home/'.config/systemd/user'
specs={'arc-bus.service':'ArcWorkspace/arc-bus/arcbus.py',
       'arc-reports.service':'Desktop/arc/scripts/serve-reports.py'}
# All preconditions before mutation. A source reappearing requires a fresh review.
for unit,relative in specs.items():
 if not (units/unit).is_file() or (home/relative).exists():raise SystemExit('precondition changed')
backup=Path(tempfile.mkdtemp(prefix='missing-source-unit-guards-20261204.',dir=home/'LOCI-Archive/reports'))
os.chmod(backup,0o700)
for unit,relative in specs.items():
 saved=backup/unit;saved.write_bytes((units/unit).read_bytes());saved.chmod(0o600)
 d=units/(unit+'.d');d.mkdir(mode=0o700,exist_ok=True)
 if d.is_symlink() or not stat.S_ISDIR(d.lstat().st_mode):raise SystemExit('unsafe drop-in directory')
 path=d/'90-arc-missing-source-guard.conf'
 # Missing source skips startup; bounded retries also apply if it later reappears.
 content=f'[Unit]\nConditionPathExists=%h/{relative}\nStartLimitIntervalSec=300\nStartLimitBurst=3\n'
 if path.exists():
  if path.is_symlink() or path.read_text()!=content:raise SystemExit('existing different drop-in; preserved')
 else:
  fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as out:out.write(content)
subprocess.run(['systemctl','--user','daemon-reload'],check=True,timeout=10)
for unit,relative in specs.items():
 if (home/relative).exists():raise SystemExit('source appeared; review before restarting')
 subprocess.run(['systemctl','--user','restart',unit],check=True,timeout=10)
status=subprocess.run(['systemctl','--user','show',*specs,'-p','Id','-p','ActiveState','-p','SubState','-p','ConditionResult','-p','NRestarts'],capture_output=True,text=True,check=True,timeout=10)
receipt={'backup':str(backup),'status':status.stdout,'rollback':'Remove only the newly added 90-arc-missing-source-guard.conf files, daemon-reload; do not restart until source/release is reconciled.'}
p=backup/'receipt.json';p.write_text(json.dumps(receipt,indent=2));p.chmod(0o600)
print(json.dumps(receipt))
