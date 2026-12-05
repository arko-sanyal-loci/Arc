"""Offline, metadata-only ArcNet topology. Inputs are supplied, never discovered.

Opaque refs must be locally assigned aliases, never account, network or memory IDs.
Evidence is an attestation supplied by a caller, not authentication performed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import re
from types import MappingProxyType


class Domain(str, Enum):
    DEVICES = "devices"
    WORKSPACES = "isolated-workspaces"
    GOOGLE_WORKSPACE = "google-workspace"
    SERVICES = "servers-services"
    APPLICATIONS = "applications-github-redundancy"


class Kind(str, Enum):
    WORKSTATION = "workstation"
    LAPTOP = "laptop"
    WORKSPACE = "workspace"
    GOOGLE_WORKSPACE = "google-workspace"
    SERVER = "server"
    SERVICE = "service"
    KVM = "kvm"
    APPLICATION = "application"


DOMAIN_FOR_KIND = MappingProxyType({
    Kind.WORKSTATION: Domain.DEVICES, Kind.LAPTOP: Domain.DEVICES,
    Kind.WORKSPACE: Domain.WORKSPACES, Kind.GOOGLE_WORKSPACE: Domain.GOOGLE_WORKSPACE,
    Kind.SERVER: Domain.SERVICES, Kind.SERVICE: Domain.SERVICES,
    Kind.KVM: Domain.SERVICES, Kind.APPLICATION: Domain.APPLICATIONS,
})


class State(str, Enum):
    UNKNOWN = "unknown"
    DECLARED = "declared"
    VERIFIED = "independently-verified"
    STALE = "stale"


class EvidenceKind(str, Enum):
    DECLARATION = "declaration"
    INVENTORY = "independent-inventory"
    TELEMETRY = "independent-telemetry"
    RESTORE_TEST = "restore-test"
    FAILOVER_TEST = "failover-test"


class RelationKind(str, Enum):
    RUNS_ON = "runs-on"
    DEPENDS_ON = "depends-on"
    REDUNDANCY = "redundancy"


class Metric(str, Enum):
    AVAILABILITY_PERCENT = "availability-percent"
    LATENCY_MS = "latency-ms"
    UTILIZATION_PERCENT = "utilization-percent"


class SoftwareRole(str, Enum):
    ADMIN = "admin-software"
    OPERATOR = "operator-software"


def _ref(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value):
        raise ValueError("refs must be short opaque lowercase aliases")


def _enum(value: object, expected: type[Enum]) -> None:
    if not isinstance(value, expected):
        raise ValueError(f"expected {expected.__name__}")


def _time(value: int) -> None:
    if type(value) is not int or not 0 <= value <= 253402300799:
        raise ValueError("expected bounded UTC epoch seconds")


def _tuple(value: tuple, item_type: type, limit: int) -> None:
    if type(value) is not tuple or len(value) > limit or any(type(x) is not item_type for x in value):
        raise ValueError("expected bounded immutable typed tuple")


@dataclass(frozen=True)
class Evidence:
    ref: str
    subject_ref: str
    owner_ref: str
    kind: EvidenceKind
    observed_at: int

    def __post_init__(self) -> None:
        for value in (self.ref, self.subject_ref, self.owner_ref):
            _ref(value)
        _enum(self.kind, EvidenceKind)
        _time(self.observed_at)


@dataclass(frozen=True)
class Node:
    ref: str
    owner_ref: str
    kind: Kind
    # Role describes installed/admin software responsibility, never memory access.
    role: SoftwareRole | None = None

    def __post_init__(self) -> None:
        _ref(self.ref)
        _ref(self.owner_ref)
        _enum(self.kind, Kind)
        if self.role is not None:
            _enum(self.role, SoftwareRole)
            if self.kind != Kind.WORKSPACE:
                raise ValueError("software roles belong to isolated workspaces")


@dataclass(frozen=True)
class Relation:
    ref: str
    owner_ref: str
    source_ref: str
    target_ref: str
    kind: RelationKind

    def __post_init__(self) -> None:
        for value in (self.ref, self.owner_ref, self.source_ref, self.target_ref):
            _ref(value)
        _enum(self.kind, RelationKind)
        if self.source_ref == self.target_ref:
            raise ValueError("self relations are not topology links")


@dataclass(frozen=True)
class Measurement:
    node_ref: str
    metric: Metric
    value: float | None
    evidence_ref: str | None = None

    def __post_init__(self) -> None:
        _ref(self.node_ref)
        _enum(self.metric, Metric)
        if self.evidence_ref is not None:
            _ref(self.evidence_ref)
        if self.value is not None:
            if type(self.value) not in (int, float):
                raise ValueError("measurement must be numeric or unknown")
            ceiling = 100 if self.metric != Metric.LATENCY_MS else 86_400_000
            if not 0 <= self.value <= ceiling or not math.isfinite(self.value):
                raise ValueError("measurement out of bounds")


@dataclass(frozen=True)
class GitHubIssue:
    node_ref: str
    repository: str
    number: int
    # Merely a caller-supplied status reference, never a live issue observation.
    status: str = "unknown"

    def __post_init__(self) -> None:
        _ref(self.node_ref)
        _repo(self.repository)
        if type(self.number) is not int or not 1 <= self.number <= 2**31 - 1:
            raise ValueError("invalid issue number")
        if self.status not in ("unknown", "open", "closed"):
            raise ValueError("invalid referenced issue status")

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repository}/issues/{self.number}"


def _repo(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", value):
        raise ValueError("expected owner/repository, no URL or credentials")


@dataclass(frozen=True)
class Topology:
    nodes: tuple[Node, ...] = ()
    relations: tuple[Relation, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    measurements: tuple[Measurement, ...] = ()
    issues: tuple[GitHubIssue, ...] = ()
    approved_repositories: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for values, cls, limit in ((self.nodes, Node, 128), (self.relations, Relation, 256),
                                   (self.evidence, Evidence, 512), (self.measurements, Measurement, 384),
                                   (self.issues, GitHubIssue, 256), (self.approved_repositories, str, 32)):
            _tuple(values, cls, limit)
        for repo in self.approved_repositories:
            _repo(repo)
        subjects = self.nodes + self.relations
        if len({x.ref for x in subjects}) != len(subjects):
            raise ValueError("subject refs must be unique")
        if len({x.ref for x in self.evidence}) != len(self.evidence):
            raise ValueError("evidence refs must be unique")
        nodes = {x.ref for x in self.nodes}
        owners = {x.ref: x.owner_ref for x in subjects}
        for link in self.relations:
            if link.source_ref not in nodes or link.target_ref not in nodes:
                raise ValueError("dangling topology relation")
        for item in self.evidence:
            if owners.get(item.subject_ref) != item.owner_ref:
                raise ValueError("evidence requires matching subject owner")
        evidence = {x.ref: x for x in self.evidence}
        if len({(x.node_ref, x.metric) for x in self.measurements}) != len(self.measurements):
            raise ValueError("duplicate measurement")
        for item in self.measurements:
            if item.node_ref not in nodes:
                raise ValueError("unknown measured node")
            if item.evidence_ref is not None:
                proof = evidence.get(item.evidence_ref)
                if proof is None or proof.subject_ref != item.node_ref or proof.kind != EvidenceKind.TELEMETRY:
                    raise ValueError("measurement requires node telemetry evidence")
            elif item.value is not None:
                raise ValueError("numeric measurement requires evidence")
        for issue in self.issues:
            if issue.node_ref not in nodes or issue.repository not in self.approved_repositories:
                raise ValueError("issue outside approved node/repository scope")


@dataclass(frozen=True)
class NodeStatus:
    node: Node
    state: State
    # All three slots exist; absent or stale telemetry has value None.
    metrics: tuple[tuple[Metric, float | None], ...]


@dataclass(frozen=True)
class LinkStatus:
    link: Relation
    state: State


@dataclass(frozen=True)
class DomainStatus:
    domain: Domain
    nodes: tuple[NodeStatus, ...]


@dataclass(frozen=True)
class Projection:
    as_of: int
    domains: tuple[DomainStatus, ...]
    links: tuple[LinkStatus, ...]
    issues: tuple[GitHubIssue, ...]


def _state(proofs: tuple[Evidence, ...], now: int, max_age: int,
           accepted: tuple[EvidenceKind, ...]) -> State:
    proofs = tuple(p for p in proofs if p.kind in accepted or p.kind == EvidenceKind.DECLARATION)
    fresh = tuple(p for p in proofs if 0 <= now - p.observed_at <= max_age)
    if any(p.kind in accepted for p in fresh):
        return State.VERIFIED
    if any(p.kind == EvidenceKind.DECLARATION for p in fresh):
        return State.DECLARED
    # Future timestamps cannot attest current state and are treated as unknown.
    if any(p.observed_at <= now for p in proofs):
        return State.STALE
    return State.UNKNOWN


def project(topology: Topology, *, now: int, max_age_seconds: int = 86400) -> Projection:
    """Create a deterministic five-vertex view; perform no IO or access checks.

    Caller must establish the independence and provenance of supplied evidence.
    A VERIFIED inventory is not proof of deployment health or memory permissions.
    """
    if type(topology) is not Topology:
        raise ValueError("expected Topology")
    _time(now)
    if type(max_age_seconds) is not int or not 1 <= max_age_seconds <= 31_536_000:
        raise ValueError("freshness window must be 1 second through 1 year")
    inventory = (EvidenceKind.INVENTORY, EvidenceKind.TELEMETRY)
    def proofs(ref: str) -> tuple[Evidence, ...]:
        return tuple(e for e in topology.evidence if e.subject_ref == ref)
    def node_status(node: Node) -> NodeStatus:
        metrics = []
        for metric in Metric:
            item = next((m for m in topology.measurements if m.node_ref == node.ref and m.metric == metric), None)
            proof = tuple(e for e in proofs(node.ref) if item and e.ref == item.evidence_ref)
            value = item.value if item and _state(proof, now, max_age_seconds, (EvidenceKind.TELEMETRY,)) == State.VERIFIED else None
            metrics.append((metric, value))
        return NodeStatus(node, _state(proofs(node.ref), now, max_age_seconds, inventory), tuple(metrics))
    domains = tuple(DomainStatus(domain, tuple(node_status(n) for n in topology.nodes
                                              if DOMAIN_FOR_KIND[n.kind] == domain)) for domain in Domain)
    links = tuple(LinkStatus(link, _state(proofs(link.ref), now, max_age_seconds,
                      (EvidenceKind.RESTORE_TEST, EvidenceKind.FAILOVER_TEST)
                      if link.kind == RelationKind.REDUNDANCY else inventory)) for link in topology.relations)
    return Projection(now, domains, links, topology.issues)
