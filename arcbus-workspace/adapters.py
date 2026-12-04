"""Explicit CLI adapters; no background execution or inherited app credentials."""
import json
import re
import shutil
import subprocess
from core import text

def run(binary, args):
    executable = shutil.which(binary)
    if not executable: raise RuntimeError(binary + ' CLI is not installed')
    try:
        result = subprocess.run([executable,*args],capture_output=True,text=True,timeout=30)
    except (OSError,subprocess.SubprocessError):
        raise RuntimeError(binary + ' did not complete; inspect authentication and runtime in your terminal') from None
    if result.returncode:
        raise RuntimeError(binary + ' command failed; inspect authentication, supported commands and network access in your terminal')
    return result.stdout

def github_status(repository):
    if not isinstance(repository,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository) or any(p.startswith('-') for p in repository.split('/')):
        raise ValueError('Repository must be owner/name')
    return json.loads(run('gh',['api','repos/'+repository,'--jq','{full_name,private,default_branch,html_url}']))

def marketplace():
    return {'catalog':json.loads(run('codex',['plugin','list','--available','--json'])),
            'installed_by_this_call':False,'purchased_by_this_call':False}

def codex_send(store, thread, message):
    thread = text(thread,'thread',200); message = text(message)
    run('codex',['queue','--thread',thread,'--message',message])
    with store.transaction() as db: store.event(db,'codex.queued',{'thread':thread})
    return {'queued':True,'thread':thread,'execution_confirmed':False}
