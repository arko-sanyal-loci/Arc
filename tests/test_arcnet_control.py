"""Owned temporary control metadata and generated keys only; no network/devices."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from core.arcnet_control import ControlPlane,Identity,canonical,verify_release


class ArcNetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'control';self.now=1000.
        self.key=b's'*32;self.vault=b'v'*32
        self.cp=ControlPlane(self.root,state_key=self.key,vault_key=self.vault,clock=lambda:self.now,policy_admit=lambda node,job:True)
        self.addCleanup(self.cp.close)
        self.admin=Identity('https://accounts.google.com','fixture-human-sub')
        self.arc=Identity('arcnet://workloads','fixture-arc-service')
        self.director=Identity('https://accounts.google.com','fixture-director-sub')
        self.cp.provision_identity(self.admin,'arko','administrator')
        self.cp.provision_identity(self.arc,'arc','arc_service')
        self.cp.provision_identity(self.director,'arc','arc_director')

    def node(self):
        invite=self.cp.enroll_token(self.admin,'Synthetic workstation',('probe','inventory','stage_release','apply_release'))
        registered=self.cp.register(invite['enrollment_token'])
        self.cp.approve_node(self.admin,registered['node_id'])
        return registered

    def event(self,seq,kind='poll',payload=None,event_id=None):
        return dict(event_id=event_id or 'event-'+str(seq),sequence=seq,kind=kind,payload={} if payload is None else payload)

    def test_roles_are_current_subject_bindings_never_email_or_supplied_principal(self):
        with self.assertRaises(PermissionError):self.cp.snapshot(Identity(self.admin.issuer,'arko.sanyal@example.test'))
        with self.assertRaises(PermissionError):self.cp.enroll_token(self.director,'node',('probe',))
        self.cp.provision_identity(self.admin,'arko','administrator',active=False)
        with self.assertRaises(PermissionError):self.cp.snapshot(self.admin)

    def test_enrollment_is_expiring_single_use_and_pending_before_approval(self):
        invite=self.cp.enroll_token(self.admin,'Fixture',('probe',));node=self.cp.register(invite['enrollment_token'])
        with self.assertRaises(PermissionError):self.cp.register(invite['enrollment_token'])
        with self.assertRaises(PermissionError):self.cp.node_event(node['device_token'],self.event(1))
        stale=self.cp.enroll_token(self.admin,'Stale',('probe',));self.now+=601
        with self.assertRaises(PermissionError):self.cp.register(stale['enrollment_token'])
        raw=(self.root/'arcnet.sqlite3').read_bytes()
        self.assertNotIn(invite['enrollment_token'].encode(),raw)
        self.assertNotIn(node['device_token'].encode(),raw)

    def test_jobs_require_device_capability_and_human_approval(self):
        node=self.node();job=self.cp.create_job(self.director,node['node_id'],'probe',{},request_id='fixture-probe')
        self.assertIsNone(self.cp.node_event(node['device_token'],self.event(1))['job'])
        with self.assertRaises(PermissionError):self.cp.approve_job(self.director,job['job_id'])
        self.cp.approve_job(self.admin,job['job_id'])
        reply=self.cp.node_event(node['device_token'],self.event(2))
        self.assertEqual(reply['job']['id'],job['job_id'])
        self.assertFalse(reply['progress_verified'])
        with self.assertRaises(ValueError):self.cp.create_job(self.admin,node['node_id'],'probe',{'shell':'never run'},request_id='bad')
        with self.assertRaises(RuntimeError):self.cp.create_job(self.admin,node['node_id'],'apply_release',{'release_id':'unqualified'},request_id='bad')

    def test_lost_ack_replay_does_not_claim_a_second_job_or_mutate_evidence(self):
        node=self.node()
        jobs=[self.cp.create_job(self.admin,node['node_id'],'probe',{},request_id='fixture-probe-'+str(i)) for i in range(2)]
        for job in jobs:self.cp.approve_job(self.admin,job['job_id'])
        event=self.event(1);first=self.cp.node_event(node['device_token'],event)
        self.assertEqual(self.cp.node_event(node['device_token'],event),first)
        self.assertEqual(sum(j['state']=='claimed' for j in self.cp.snapshot(self.admin)['jobs']),1)
        with self.assertRaises(ValueError):self.cp.node_event(node['device_token'],dict(event,kind='heartbeat',payload={'summary':'changed'}))
        with self.assertRaises(ValueError):self.cp.node_event(node['device_token'],self.event(1,event_id='different'))

    def test_reported_outcome_is_not_verified_completion_and_no_automatic_retry(self):
        node=self.node();job=self.cp.create_job(self.admin,node['node_id'],'inventory',{},request_id='fixture-inventory');self.cp.approve_job(self.admin,job['job_id'])
        self.cp.node_event(node['device_token'],self.event(1))
        result=self.cp.node_event(node['device_token'],self.event(2,'job_result',dict(job_id=job['job_id'],state='reported_complete',evidence_sha256='a'*64)))
        self.assertFalse(result['progress_verified'])
        self.assertEqual(self.cp.snapshot(self.admin)['jobs'][0]['state'],'reported_complete')
        self.assertIsNone(self.cp.node_event(node['device_token'],self.event(3))['job'])

    def test_cross_node_results_and_revoked_credentials_are_refused(self):
        first=self.node();second=self.node();job=self.cp.create_job(self.admin,first['node_id'],'probe',{},request_id='fixture-probe');self.cp.approve_job(self.admin,job['job_id'])
        self.cp.node_event(first['device_token'],self.event(1))
        with self.assertRaises(ValueError):self.cp.node_event(second['device_token'],self.event(1,'job_result',dict(job_id=job['job_id'],state='failed',evidence_sha256='a'*64)))
        self.cp.revoke_node(self.admin,first['node_id'])
        with self.assertRaises(PermissionError):self.cp.node_event(first['device_token'],self.event(2))
        self.assertEqual(self.cp.snapshot(self.admin)['jobs'][0]['state'],'unknown')

    def test_restart_retains_receipt_and_current_role_revocation(self):
        node=self.node();event=self.event(1,'heartbeat',{'agent_version':'0.1.0','uptime_seconds':10,'active_jobs':0,'health':'unknown'})
        first=self.cp.node_event(node['device_token'],event)
        other=ControlPlane(self.root,state_key=self.key,vault_key=self.vault,clock=lambda:self.now,policy_admit=lambda node,job:True)
        try:self.assertEqual(other.node_event(node['device_token'],event),first)
        finally:other.close()

    def test_concurrent_same_envelope_gets_one_durable_receipt(self):
        node=self.node();event=self.event(1)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:self.cp.node_event(node['device_token'],event),range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.cp.db.execute('SELECT count(*) FROM receipts').fetchone()[0],1)

    def test_missing_policy_holds_jobs_and_revocation_cannot_replay_prior_claim(self):
        node=self.node();job=self.cp.create_job(self.admin,node['node_id'],'probe',{},request_id='policy-guard')
        self.cp.approve_job(self.admin,job['job_id']);self.cp.policy_admit=None
        held=self.cp.node_event(node['device_token'],self.event(1))
        self.assertIsNone(held['job']);self.assertEqual(held['hold_reason'],'required_policy_unavailable')
        self.cp.policy_admit=lambda node,job:True
        poll=self.event(2);claimed=self.cp.node_event(node['device_token'],poll)
        self.assertEqual(claimed['job']['id'],job['job_id'])
        self.cp.policy_admit=lambda node,job:False
        self.assertIsNone(self.cp.node_event(node['device_token'],poll)['job'])
        self.cp.policy_admit=lambda node,job:True
        self.assertIsNone(self.cp.node_event(node['device_token'],poll)['job'])
        self.assertEqual(self.cp.snapshot(self.admin)['jobs'][0]['state'],'unknown')

    def test_completed_job_is_not_resurrected_by_old_poll_receipt(self):
        node=self.node();job=self.cp.create_job(self.admin,node['node_id'],'probe',{},request_id='completed')
        self.cp.approve_job(self.admin,job['job_id']);poll=self.event(1)
        self.cp.node_event(node['device_token'],poll)
        self.cp.node_event(node['device_token'],self.event(2,'job_result',dict(job_id=job['job_id'],state='reported_complete',evidence_sha256='a'*64)))
        self.assertIsNone(self.cp.node_event(node['device_token'],poll)['job'])

    def test_vault_human_cannot_read_and_service_cannot_provision(self):
        ref=self.cp.put_vault(self.admin,'fixture-ref','fixture-purpose','synthetic-secret-value')
        self.assertEqual(ref['version'],1)
        with self.assertRaises(PermissionError):self.cp.use_vault(self.admin,'fixture-ref','fixture-purpose',lambda value:None)
        with self.assertRaises(PermissionError):self.cp.put_vault(self.arc,'other','purpose','value')
        seen=[];reply=self.cp.use_vault(self.arc,'fixture-ref','fixture-purpose',lambda value:seen.append(value))
        self.assertEqual(seen,[b'synthetic-secret-value']);self.assertNotIn('synthetic-secret-value',json.dumps(reply))
        with self.assertRaises(PermissionError):self.cp.use_vault(self.arc,'fixture-ref','other-purpose',lambda value:None)
        row=self.cp.db.execute('SELECT encrypted FROM vault').fetchone()[0]
        self.assertNotIn(b'synthetic-secret-value',row)
        self.cp.db.execute('UPDATE vault SET encrypted=?',(row[:-1]+bytes([row[-1]^1]),))
        with self.assertRaises(Exception):self.cp.use_vault(self.arc,'fixture-ref','fixture-purpose',lambda value:None)

    def test_wrong_keys_fail_before_rotation_and_prior_ciphertexts_are_preserved(self):
        self.cp.put_vault(self.admin,'versions','old-purpose','first-secret')
        old=self.cp.db.execute('SELECT encrypted FROM vault WHERE id=?',('versions',)).fetchone()[0]
        self.cp.put_vault(self.admin,'versions','new-purpose','second-secret')
        self.assertEqual(self.cp.db.execute('SELECT count(*) FROM vault WHERE id=?',('versions',)).fetchone()[0],2)
        self.assertEqual(self.cp.db.execute('SELECT encrypted FROM vault WHERE id=? AND version=1',('versions',)).fetchone()[0],old)
        with self.assertRaises(PermissionError):self.cp.use_vault(self.arc,'versions','old-purpose',lambda _:None)
        for state,vault in ((b'x'*32,self.vault),(self.key,b'x'*32)):
            with self.subTest(state_key_correct=state==self.key),self.assertRaises(ValueError):ControlPlane(self.root,state_key=state,vault_key=vault)
        self.assertEqual(self.cp.db.execute('SELECT count(*) FROM vault WHERE id=?',('versions',)).fetchone()[0],2)

    def test_state_permissions_and_unknown_schema_are_preserved(self):
        unsafe=Path(self.tmp.name)/'unsafe';unsafe.mkdir(mode=0o755);unsafe.chmod(0o755)
        with self.assertRaises(ValueError):ControlPlane(unsafe,state_key=self.key)
        self.assertEqual(unsafe.stat().st_mode&0o777,0o755)
        foreign=Path(self.tmp.name)/'foreign';foreign.mkdir(mode=0o700);path=foreign/'arcnet.sqlite3'
        db=sqlite3.connect(path);db.execute('CREATE TABLE user_records(value)');db.commit();db.close();path.chmod(0o600)
        before=path.read_bytes()
        with self.assertRaises(ValueError):ControlPlane(foreign,state_key=self.key)
        self.assertEqual(before,path.read_bytes())


class ReleaseTests(unittest.TestCase):
    def test_signature_expiry_target_and_anti_downgrade_do_not_authorize_install(self):
        key=Ed25519PrivateKey.generate();pub=key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        manifest=dict(release_id='fixture-release',platform='linux',architecture='x86_64',counter=2,expires=2000.,artifact_sha256='a'*64,artifact_bytes=4096)
        signature=base64.b64encode(key.sign(canonical(manifest))).decode()
        def verify(m=manifest,sig=signature,minimum=1,now=1000.):
            return verify_release(m,sig,pub,platform='linux',architecture='x86_64',minimum_counter=minimum,now=now)
        result=verify();self.assertTrue(result['signature_verified']);self.assertFalse(result['installation_authorized']);self.assertFalse(result['artifact_verified'])
        for mutation in ({'counter':1},{'expires':999},{'platform':'android'},{'artifact_sha256':'b'*64}):
            with self.subTest(mutation=mutation),self.assertRaises(Exception):verify(dict(manifest,**mutation))
        with self.assertRaises(PermissionError):verify(minimum=2)
        with self.assertRaises(PermissionError):verify(now=2001)
