"""Build a read-only shadow outcome report from bounded, sanitized fixture JSON."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

OPERATIONS=frozenset({"retrieval","compression","symbol_lookup","routing_advice","artifact_quality"})
OUTCOMES=frozenset({"success","failure","inconclusive"})
ATTEMPT=frozenset({"scope","request_id","attempt_id","operation","candidate_sha256","producer_id","started_at"})
RECEIPT=frozenset({"scope","request_id","attempt_id","operation","candidate_sha256","reviewer_id","observed_at",
                  "artifact_sha256","rubric_sha256","outcome"})
TAG=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
HASH=re.compile(r"[0-9a-f]{64}\Z")
MAX_BYTES=4*1024*1024


def read(path):
    with Path(path).open("rb") as f:
        value=f.read(MAX_BYTES+1)
    if len(value)>MAX_BYTES:
        raise ValueError("fixture exceeds input bound")
    return value


def observe_time(value):
    if not isinstance(value,str) or len(value)>35 or "T" not in value:
        raise ValueError("invalid event time")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp requires timezone")
    return dt.astimezone(timezone.utc)


def require_match(value,regex):
    if not isinstance(value,str) or not regex.fullmatch(value):
        raise ValueError("invalid ID or hash")
    return value


def parse(raw,shape):
    # A duplicate JSON key must not hide an earlier conflicting value.
    def unique(items):
        result={}
        for k,v in items:
            if k in result: raise ValueError("duplicate field")
            result[k]=v
        return result
    data=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(data,list):
        raise ValueError("expected JSON array")
    return data


def validate(row,shape):
    if not isinstance(row,dict) or set(row)!=shape:
        raise ValueError("unknown/missing fields in metadata")
    for k,v in row.items():
        if k.endswith("_sha256"):
            require_match(v,HASH)
        elif k.endswith("_at"):
            observe_time(v)
        elif k=="operation":
            if not isinstance(v,str) or v not in OPERATIONS: raise ValueError("unknown operation")
        elif k=="outcome":
            if not isinstance(v,str) or v not in OUTCOMES: raise ValueError("unknown outcome")
        else:
            require_match(v,TAG)
    return row


def evaluate(attempts,receipts,*,scope,rubric,reviewer):
    require_match(scope,TAG);require_match(rubric,HASH);require_match(reviewer,TAG)
    ordered=defaultdict(list)
    witnesses=defaultdict(list)
    totals=Counter()
    for row in attempts:
        try:
            row=validate(row,ATTEMPT)
        except (ValueError,OverflowError):
            totals["rejected_schema_attempt"]+=1
            continue
        if row["scope"]!=scope:
            totals["rejected_scope_attempt"]+=1
            continue
        bucket=ordered[(row["request_id"],row["attempt_id"])]
        if row in bucket:
            totals["duplicate_attempt"]+=1
        else:
            bucket.append(row)
    # Receipt manifest is already digest-bound; schema defects are logged without copying raw content.
    for row in receipts:
        try:
            row=validate(row,RECEIPT)
        except (ValueError,OverflowError):
            totals["rejected_schema_receipt"]+=1
            continue
        if row["scope"]!=scope:
            totals["rejected_scope_receipt"]+=1
            continue
        key=(row["request_id"],row["attempt_id"])
        if key not in ordered:
            totals["unmatched_receipt"]+=1
        elif row in witnesses[key]:
            totals["duplicate_receipt"]+=1
        else:
            witnesses[key].append(row)

    accepted=defaultdict(list)
    blocked_requests=set()
    for key,items in ordered.items():
        if len(items)!=1:
            totals["conflicting_attempt"]+=1
            blocked_requests.add(key[0])
            continue
        row=items[0]
        matches=witnesses[key]
        if len(matches)>1:
            totals["conflicting_receipt"]+=1
            blocked_requests.add(key[0])
            continue
        if not matches:
            totals["awaiting_outcome"]+=1
            continue
        witness=matches[0]
        if (witness["reviewer_id"]!=reviewer or witness["reviewer_id"]==row["producer_id"] or witness["rubric_sha256"]!=rubric or
                any(witness[k]!=row[k] for k in ("operation","candidate_sha256")) or
                observe_time(witness["observed_at"])<observe_time(row["started_at"])):
            totals["rejected_unbound_receipt"]+=1
            blocked_requests.add(key[0])
            continue
        if witness["outcome"]=="inconclusive":
            totals["inconclusive_not_counted"]+=1
            continue
        accepted[key[0]].append(witness)

    counters=defaultdict(Counter)
    for req,matches in accepted.items():
        if req in blocked_requests:
            totals["withheld_conflicted_request"]+=1
            continue
        if len(matches)!=1:
            totals["ambiguous_multiple_verified_retries"]+=1
            continue
        outcome=matches[0]
        counters[outcome["operation"]][outcome["outcome"]]+=1
        totals["admitted_outcomes"]+=1
    return {"schema":"arc.learning.shadow.v1","apply":False,"writes_live":False,"promotes_fact":False,
            "updates_weights":False,"status":"shadow_only",
            "counters":dict(sorted(totals.items())),
            "by_operation":{k:{"reviewer_success":v["success"],"reviewer_failure":v["failure"]}
                            for k,v in sorted(counters.items())},
            "coverage_note":"Review-bound example counts, not measured causal learning or production quality."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--attempts",required=True)
    p.add_argument("--receipts",required=True)
    p.add_argument("--trusted-receipts-sha256",required=True,
                   help="independently retained expected digest, not one read from the supplied receipt file")
    p.add_argument("--scope",required=True)
    p.add_argument("--rubric-sha256",required=True)
    p.add_argument("--trusted-reviewer",required=True)
    opt=p.parse_args()
    try:
        raw=read(opt.receipts)
        expected=require_match(opt.trusted_receipts_sha256,HASH)
        actual=hashlib.sha256(raw).hexdigest()
        if actual!=expected:
            raise ValueError("receipt manifest does not match independent digest")
        result=evaluate(parse(read(opt.attempts),ATTEMPT),parse(raw,RECEIPT),scope=opt.scope,rubric=opt.rubric_sha256,reviewer=opt.trusted_reviewer)
    except (OSError,ValueError,TypeError,UnicodeError,OverflowError,RecursionError):
        p.exit(2,"shadow bridge: unable to read, validate or bind supplied metadata/receipts\n")
    print(json.dumps(result,sort_keys=True,indent=2))
if __name__=="__main__":
    main()
