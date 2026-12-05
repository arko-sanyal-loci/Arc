"""Explicit single-worker ArcNet factory; importing this module creates no state."""
import json
import os
import stat
from core.arcnet_control import ControlPlane
from core.arcnet_web import create_arcnet_app
from core.arcnet_topology import Topology,Node,Kind,SoftwareRole,Evidence,EvidenceKind


def owner_file(path, *, limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise ValueError('operator-owned private regular file required')
        if info.st_size>limit:raise ValueError('configuration bound exceeded')
        with os.fdopen(fd,'rb',closefd=False) as source:data=source.read(limit+1)
        if len(data)>limit:raise ValueError('configuration bound exceeded')
        return data
    finally:os.close(fd)


def load_control(env=None):
    env=os.environ if env is None else env
    if env.get('WEB_CONCURRENCY','1')!='1' or env.get('ARCNET_WORKERS','1')!='1':
        raise ValueError('this reviewed session profile requires exactly one worker')
    if not env.get('ARCNET_STATE_DIR') or not env.get('ARCNET_STATE_KEY_FILE'):
        raise ValueError('explicit control metadata directory and private state key required')
    state_key=owner_file(env['ARCNET_STATE_KEY_FILE'],limit=32)
    vault_key=owner_file(env['ARCNET_VAULT_KEY_FILE'],limit=32) if env.get('ARCNET_VAULT_KEY_FILE') else None
    # No dispatch hook is created from environment/module names or agent claims.
    # Default is a hold until a separately reviewed current policy verifier exists.
    return ControlPlane(env['ARCNET_STATE_DIR'],state_key=state_key,vault_key=vault_key)


def reported_topology(path):
    """Owner-authored declarations only. No file can self-assert verification."""
    def pairs(items):
        data={}
        for key,value in items:
            if key in data:raise ValueError('duplicate configuration field')
            data[key]=value
        return data
    raw=owner_file(path,limit=32768)
    data=json.loads(raw,object_pairs_hook=pairs)
    if type(data) is not dict or set(data)!={'reported_at','nodes'} or type(data['nodes']) is not list or len(data['nodes'])>128:
        raise ValueError('exact bounded declaration file required')
    if type(data['reported_at']) is not int or not 0<=data['reported_at']<=253402300799:raise ValueError('bounded UTC declaration time required')
    nodes=[];evidence=[]
    for index,item in enumerate(data['nodes']):
        if type(item) is not dict or set(item)!={'ref','owner_ref','kind','role','reported_provisioned'} or type(item['reported_provisioned']) is not bool:
            raise ValueError('exact software inventory declaration required')
        node=Node(item['ref'],item['owner_ref'],Kind(item['kind']),SoftwareRole(item['role']) if item['role'] is not None else None)
        nodes.append(node)
        if item['reported_provisioned']:
            evidence.append(Evidence('declaration-'+str(index),node.ref,node.owner_ref,EvidenceKind.DECLARATION,data['reported_at']))
    return Topology(nodes=tuple(nodes),evidence=tuple(evidence))


def create_app():
    env=os.environ
    origin=env.get('ARCNET_PUBLIC_ORIGIN')
    if origin!='https://billo.tech':
        raise ValueError('this deployment target must explicitly be https://billo.tech with /arcnet routing')
    secret=env.get('GOOGLE_CLIENT_SECRET')
    if env.get('ARCNET_GOOGLE_CLIENT_SECRET_FILE'):
        secret=owner_file(env['ARCNET_GOOGLE_CLIENT_SECRET_FILE'],limit=4096).decode().strip()
    if bool(env.get('GOOGLE_CLIENT_ID'))!=bool(secret):raise ValueError('complete Google configuration required before state initialization')
    topology=reported_topology(env['ARCNET_REPORTED_TOPOLOGY_FILE']) if env.get('ARCNET_REPORTED_TOPOLOGY_FILE') else Topology()
    control=load_control(env)
    try:
        app=create_arcnet_app(control,origin=origin,google_client_id=env.get('GOOGLE_CLIENT_ID'),google_client_secret=secret,topology=topology)
    except BaseException:
        control.close();raise
    app.state.arcnet_control=control
    @app.on_event('shutdown')
    async def shutdown():control.close()
    return app
