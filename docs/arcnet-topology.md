# ArcNet metadata topology

`core.arcnet_topology` supplies a source-only, standard-library projection for a command center. It does not discover infrastructure, query providers, use OAuth, read records, run workloads, or create issues. Empty defaults make no provisioning claims. A caller supplies a bounded `Topology` and an explicit UTC epoch `now`; `project` returns frozen dataclasses containing tuples. `dataclasses.asdict` produces an ordinary JSON-serializable view for an existing control plane. Projection itself performs no IO and consults no clock, environment, store, account, network, device or model.

## Five vertices

The returned `domains` tuple has a stable order suitable for a pentagon map. Render these domains around a pentagon and draw `links` between node references; the module supplies data, not a new UI or layout engine.

| Vertex | Domain value | Node kinds |
| --- | --- | --- |
| Top | `devices` | Workstation, laptop |
| Upper right | `isolated-workspaces` | Isolated software workspaces such as Roza and Arko |
| Lower right | `google-workspace` | Google Workspace inventory |
| Lower left | `servers-services` | Servers, services, KVM |
| Upper left | `applications-github-redundancy` | Applications; associated GitHub references and redundancy edges |

Relationships are typed `runs-on`, `depends-on`, or `redundancy` and can cross domains. Node kind determines its single domain. Duplicate subject refs, self links and dangling references are rejected. This is an inventory/status model; an application node's existence does not prove that an application is deployed or healthy.

## Evidence and analytics

Node and relationship state is one of:

- `unknown`: no applicable evidence, or only future evidence.
- `declared`: a fresh owner-linked declaration reports the subject.
- `independently-verified`: fresh applicable independent evidence attests the subject.
- `stale`: applicable past evidence exists, but no fresh applicable evidence exists.

Freshness includes both endpoints of `0 <= now - observed_at <= max_age_seconds`; the default window is one day and callers can select one second through one year. A fresh declaration supersedes stale independent evidence as `declared`. A fresh independent attestation supersedes a declaration as `independently-verified`. Evidence refs and subject refs must be unique within their respective namespaces, and each evidence owner must match its subject's owner.

**Evidence kinds are supplied attestations, not authentication.** The integrating control plane must establish provenance, independence, ownership, timestamps, and the attested scope before constructing `Evidence`. A caller can otherwise invent an attestation. This module does not independently verify user statements, sign evidence, or grant access. Claims of provisioned KVM, Google Workspace, servers, workspaces or deployed apps should initially enter as declarations and require owner-linked independent inventory or telemetry evidence for verified status.

Every node receives three bounded analytics slots: availability percent, latency in milliseconds, and utilization percent. A numeric measurement requires matching, owner-linked `independent-telemetry` evidence for that node. Absent, unknown, future, and stale telemetry project to `None`/JSON `null`. An observed zero projects as zero. Inventory verification alone cannot populate analytics or imply measured health. A caller should aggregate raw samples upstream, then submit only approved numeric summaries; arbitrary metric names, free text, counters and raw records are unsupported. Issue `open`/`closed` values remain caller-supplied references and have no implied freshness or live verification.

A redundancy relationship becomes verified only with fresh owner-linked `restore-test` or `failover-test` evidence attached to that relationship. Duplicated nodes, inventory observations, node-only tests and dependency links do not prove redundancy. The caller must ensure that test evidence actually covers the named source and target, the claimed recovery scope, and successful restoration/failover. The projection cannot inspect a test report or infer recovery guarantees.

## Workspace boundaries and references

Roza and Arko can each have `admin-software` or `operator-software` roles. Roles describe software responsibility; they grant no permissions or access to each other's personal memory. This fleet projection has no memory-content, personal-record, account-secret, account-address or arbitrary metadata fields. It must not become a proxy for reading private records. Reference fields must contain caller-assigned opaque aliases, never real account IDs, device addresses, personal names, memory keys, tokens or encoded private data. Syntax checks reject URLs, email/IP addresses and oversized strings but cannot determine whether an otherwise valid alias embeds sensitive meaning. Sanitizing input is the caller's responsibility.

GitHub issues accept an `owner/repository` scope and positive issue number. `Topology.approved_repositories` is an explicit exact-match allowlist, empty by default; the sole generated host is `https://github.com`. Arbitrary URLs, URL credentials, query strings and unapproved repositories are rejected. Repository names must themselves be approved for the intended viewer. Issues are references only: this module neither fetches nor creates/updates/closes external issues.

Collections are exact immutable tuples: at most 128 nodes, 256 relationships, 512 attestations, 384 measurements, 256 issue references and 32 approved repositories. No mutable payload, arbitrary dictionaries or unbounded content strings are accepted. The projection preserves supplied node/relationship ordering within each fixed domain. These contracts support reuse in an existing control plane without coupling to its authorization or transport implementation.

## Synthetic example

```python
from core.arcnet_topology import (
    Evidence, EvidenceKind, Kind, Node, SoftwareRole, Topology, project,
)

# Synthetic aliases and timestamp only; no real provisioning evidence.
fixture = Topology(
    nodes=(
        Node('roza', 'synthetic-owner', Kind.WORKSPACE, SoftwareRole.ADMIN),
        Node('arko', 'synthetic-owner', Kind.WORKSPACE, SoftwareRole.ADMIN),
        Node('kvm', 'synthetic-owner', Kind.KVM),
    ),
    evidence=tuple(
        Evidence('report-' + ref, ref, 'synthetic-owner',
                 EvidenceKind.DECLARATION, 200000)
        for ref in ('roza', 'arko', 'kvm')
    ),
)
view = project(fixture, now=200000)
# All three subjects are declared; every analytics value is None.
```

Validation: `python -m unittest tests.test_arcnet_topology -v`. Fixtures are synthetic and offline, with no private records or provider credentials. Tests cover freshness, ownership, measurements versus missing telemetry, all five domains, scoped issue URLs, workspace metadata boundaries, immutable bounds and tested redundancy.
