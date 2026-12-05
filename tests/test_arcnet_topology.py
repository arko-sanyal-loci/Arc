"""Synthetic offline fixtures only; no provider or device access."""
from dataclasses import FrozenInstanceError, asdict
import json
import unittest
from core.arcnet_topology import (
    Domain, Evidence, EvidenceKind as EK, GitHubIssue, Kind, Measurement, Metric,
    Node, Relation, RelationKind as RK, SoftwareRole, State, Topology, project,
)

NOW = 200000
OWNER = 'synthetic-owner'


def proof(ref='proof', subject='kvm', kind=EK.INVENTORY, at=NOW):
    return Evidence(ref, subject, OWNER, kind, at)


def states(projection):
    return {n.node.ref: n for d in projection.domains for n in d.nodes}


class TopologyTest(unittest.TestCase):
    def test_empty_is_five_domains_not_provisioned_nodes(self):
        result = project(Topology(), now=NOW)
        self.assertEqual(tuple(d.domain for d in result.domains), tuple(Domain))
        self.assertTrue(all(not d.nodes for d in result.domains))

    def test_reported_kvm_and_workspaces_do_not_imply_provisioning(self):
        nodes = (Node('kvm', OWNER, Kind.KVM), Node('roza', OWNER, Kind.WORKSPACE, SoftwareRole.ADMIN),
                 Node('arko', OWNER, Kind.WORKSPACE, SoftwareRole.ADMIN))
        topology = Topology(nodes=nodes, evidence=tuple(proof('report-' + n.ref, n.ref, EK.DECLARATION) for n in nodes))
        result = states(project(topology, now=NOW))
        self.assertEqual({n.state for n in result.values()}, {State.DECLARED})
        self.assertTrue(all(v is None for n in result.values() for _, v in n.metrics))
        self.assertEqual(set(asdict(nodes[1])), {'ref', 'owner_ref', 'kind', 'role'})

    def test_verification_freshness_future_and_unknown(self):
        node = Node('kvm', OWNER, Kind.KVM)
        for evidence, expected in (((), State.UNKNOWN), ((proof(),), State.VERIFIED),
                                   ((proof(at=NOW-11),), State.STALE),
                                   ((proof(at=NOW+1),), State.UNKNOWN),
                                   ((proof(kind=EK.DECLARATION),), State.DECLARED)):
            with self.subTest(expected=expected):
                self.assertEqual(states(project(Topology(nodes=(node,), evidence=evidence), now=NOW,
                                                max_age_seconds=10))['kvm'].state, expected)
        boundary = Topology(nodes=(node,), evidence=(proof(at=NOW-10),))
        self.assertEqual(states(project(boundary, now=NOW, max_age_seconds=10))['kvm'].state, State.VERIFIED)
        topology = Topology(nodes=(node,), evidence=(proof(at=NOW-11), proof('report', kind=EK.DECLARATION)))
        self.assertEqual(states(project(topology, now=NOW, max_age_seconds=10))['kvm'].state, State.DECLARED)

    def test_owner_link_and_subject_required(self):
        node = Node('kvm', OWNER, Kind.KVM)
        for evidence in (Evidence('proof', 'kvm', 'other-owner', EK.INVENTORY, NOW), proof(subject='missing')):
            with self.assertRaises(ValueError):
                Topology(nodes=(node,), evidence=(evidence,))

    def test_measured_zero_distinct_from_missing_or_stale(self):
        node = Node('kvm', OWNER, Kind.KVM)
        topology = Topology(nodes=(node,), evidence=(proof(kind=EK.TELEMETRY),),
                            measurements=(Measurement('kvm', Metric.UTILIZATION_PERCENT, 0, 'proof'),))
        fresh = dict(states(project(topology, now=NOW))['kvm'].metrics)
        self.assertEqual(fresh[Metric.UTILIZATION_PERCENT], 0)
        self.assertIsNone(fresh[Metric.LATENCY_MS])
        self.assertTrue(all(v is None for _, v in states(project(topology, now=NOW+86401))['kvm'].metrics))

    def test_measurement_requires_matching_telemetry(self):
        node = Node('kvm', OWNER, Kind.KVM)
        for evidence, ref in (((), None), ((proof(),), 'proof'), ((proof(kind=EK.TELEMETRY),), 'missing')):
            with self.assertRaises(ValueError):
                Topology(nodes=(node,), evidence=evidence,
                         measurements=(Measurement('kvm', Metric.LATENCY_MS, 1, ref),))
        for value in (-1, float('nan'), float('inf'), True, 101, 10**1000):
            with self.assertRaises(ValueError):
                Measurement('kvm', Metric.UTILIZATION_PERCENT, value)

    def test_redundancy_requires_fresh_owner_linked_test_for_relation(self):
        nodes = (Node('primary', OWNER, Kind.SERVER), Node('backup', OWNER, Kind.SERVER))
        link = Relation('redundancy', OWNER, 'primary', 'backup', RK.REDUNDANCY)
        for kind, expected in ((EK.INVENTORY, State.UNKNOWN), (EK.DECLARATION, State.DECLARED),
                               (EK.RESTORE_TEST, State.VERIFIED), (EK.FAILOVER_TEST, State.VERIFIED)):
            topology = Topology(nodes=nodes, relations=(link,), evidence=(proof(subject='redundancy', kind=kind),))
            self.assertEqual(project(topology, now=NOW).links[0].state, expected)
        topology = Topology(nodes=nodes, relations=(link,), evidence=(proof(subject='primary', kind=EK.FAILOVER_TEST),))
        self.assertEqual(project(topology, now=NOW).links[0].state, State.UNKNOWN)
        topology = Topology(nodes=nodes, relations=(link,), evidence=(proof(subject='redundancy', kind=EK.FAILOVER_TEST, at=0),))
        self.assertEqual(project(topology, now=NOW).links[0].state, State.STALE)

    def test_github_exact_scope_and_fixed_host(self):
        node = Node('app', OWNER, Kind.APPLICATION)
        issue = GitHubIssue('app', 'synthetic/project', 7, 'open')
        with self.assertRaises(ValueError):
            Topology(nodes=(node,), issues=(issue,))
        topology = Topology(nodes=(node,), issues=(issue,), approved_repositories=('synthetic/project',))
        self.assertEqual(project(topology, now=NOW).issues[0].url, 'https://github.com/synthetic/project/issues/7')
        for repository in ('https://github.com/synthetic/project', 'synthetic/project?secret=x',
                           'evil.example/synthetic/project', 'synthetic/../other'):
            with self.assertRaises(ValueError):
                GitHubIssue('app', repository, 1)
        with self.assertRaises(ValueError):
            Topology(nodes=(node,), issues=(GitHubIssue('app', 'synthetic/other', 1),),
                     approved_repositories=('synthetic/project',))

    def test_all_kinds_have_one_domain(self):
        topology = Topology(nodes=tuple(Node(kind.value, OWNER, kind) for kind in Kind))
        result = project(topology, now=NOW)
        self.assertEqual(sum(len(d.nodes) for d in result.domains), len(Kind))
        self.assertEqual(len(result.domains[0].nodes), 2)
        self.assertEqual(len(result.domains[3].nodes), 3)

    def test_immutable_bounded_and_no_arbitrary_metadata(self):
        node = Node('kvm', OWNER, Kind.KVM)
        with self.assertRaises(FrozenInstanceError):
            node.ref = 'changed'
        with self.assertRaises(ValueError):
            Topology(nodes=[node])
        with self.assertRaises(ValueError):
            Topology(nodes=tuple(Node('node-' + str(i), OWNER, Kind.SERVER) for i in range(129)))
        with self.assertRaises(ValueError):
            Topology(nodes=(node, node))
        for ref in ('user@example.com', '192.0.2.1', 'https://example.com', 'memory/secret', 'x'*49):
            with self.assertRaises(ValueError):
                Node(ref, OWNER, Kind.SERVER)
        with self.assertRaises(TypeError):
            Node('kvm', OWNER, Kind.KVM, personal_memory='secret')
        with self.assertRaises(ValueError):
            Node('kvm', OWNER, 'kvm')

    def test_dangling_self_and_duplicate_links_rejected(self):
        with self.assertRaises(ValueError):
            Relation('link', OWNER, 'one', 'one', RK.RUNS_ON)
        with self.assertRaises(ValueError):
            Topology(relations=(Relation('link', OWNER, 'one', 'two', RK.RUNS_ON),))

    def test_projection_deterministic_and_serializable(self):
        topology = Topology(nodes=(Node('app', OWNER, Kind.APPLICATION),))
        self.assertEqual(project(topology, now=NOW), project(topology, now=NOW))
        self.assertIn('unknown', json.dumps(asdict(project(topology, now=NOW))))
        for invalid in (True, -1, 0, 31_536_001):
            with self.assertRaises(ValueError):
                project(topology, now=NOW, max_age_seconds=invalid)


if __name__ == '__main__':
    unittest.main()
