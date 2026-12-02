"""Offline comparison of category ranking policies, using synthetic outcomes only."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from shadow_learning_bridge import evaluate

AS_OF = "2026-10-01T00:00:00Z"
SCOPE = "synthetic-arc-replay"
REVIEWER = "fixture-reviewer"
RUBRIC = sha256(b"route must match the independent synthetic scenario rubric").hexdigest()
COST = {"quick": 100, "verify": 220, "defer": 55}
ROUTES = ("quick", "verify", "defer")
GROUP = {"facts": "evidence", "research": "evidence", "code": "build",
         "rendering": "build", "legal-research": "evidence", "image-debug": "build"}
ARMS = ("frozen", "exposure_only", "verified_no_links", "verified_with_links")


def sha256_hex(value):
    return sha256(value.encode()).hexdigest()


def calibration():
    # The exposure arm also sees attractive but unsupported claims.
    rows = []
    for category, outcomes in {
        "facts": [("verify", True)] * 4 + [("quick", False)] * 4,
        "research": [("verify", True)] * 4 + [("quick", False)] * 3,
        "code": [("verify", True)] * 3 + [("quick", False)] * 2,
        "rendering": [("quick", True)] * 5 + [("verify", False)] * 3,
    }.items():
        cases = [(route, good, "reviewed") for route, good in outcomes]
        cases += [("quick", True, "unverified")] * 8
        cases += [("quick", True, "self-reviewed"), ("quick", True, "wrong-scope"),
                  ("quick", True, "late")]
        rows.extend((category, route, good, source) for route, good, source in cases)
    return rows


def holdout():
    # Scenario oracle is authored separately from the evaluator, not learned.
    windows = [
        ("similar-regime", {"facts": ("verify", 4), "research": ("verify", 4),
             "code": ("verify", 4), "rendering": ("quick", 4),
             "legal-research": ("verify", 4), "image-debug": ("verify", 4)}),
        ("shifted-regime", {"facts": ("quick", 4), "research": ("defer", 4),
             "code": ("verify", 4), "rendering": ("quick", 4),
             "legal-research": ("defer", 4), "image-debug": ("quick", 4)}),
    ]
    return [(f"holdout-{window}-{category}-{i}",window,category,expected)
            for window, cases in windows for category,(expected,n) in cases.items()
            for i in range(n)]


def fit_routing_scores(rows, as_of=AS_OF):
    attempts, receipts, row_map = {}, defaultdict(list), {}
    for i,(category,route,outcome,source) in enumerate(rows):
        key=f"cal-{i}"
        sha=sha256_hex(key+":"+route)
        attempts[key]={"scope":SCOPE,"request_id":key,"attempt_id":"a1",
          "operation":"routing_advice","candidate_sha256":sha,"producer_id":"candidate",
          "started_at":"2026-09-01T00:00:00Z"}
        row_map[key]=(category,route,outcome)
        if source=="unverified":
            continue
        receipt={"scope":SCOPE,"request_id":key,"attempt_id":"a1",
          "operation":"routing_advice","candidate_sha256":sha,"reviewer_id":REVIEWER,
          "observed_at":"2026-09-02T00:00:00Z","artifact_sha256":sha256_hex("fixture:"+key),
          "rubric_sha256":RUBRIC,"outcome":"success" if outcome else "failure"}
        if source=="self-reviewed":
            receipt["reviewer_id"]="candidate"
        if source=="wrong-scope":
            receipt["scope"]="other"
        if source=="late":
            receipt["observed_at"]="2026-10-02T00:00:00Z"
        # Canonical UTC fixture timestamps. Strict cutoff (no eval-window data).
        if receipt["observed_at"]<as_of:
            receipts[key].append(receipt)

    frozen_data=json.dumps(dict(attempts=attempts,receipts=receipts),sort_keys=True)
    exposure, verified = defaultdict(Counter), defaultdict(Counter)
    accepted = Counter()
    for key,(category,route,good) in row_map.items():
        exposure[category][route] += 1 if good else -1
        receipt = evaluate([attempts[key]], receipts.get(key,()), scope=SCOPE,
                           rubric=RUBRIC, reviewer=REVIEWER)
        bucket=receipt["by_operation"].get("routing_advice",{})
        verified[category][route] += bucket.get("reviewer_success",0)-bucket.get("reviewer_failure",0)
        accepted.update(receipt["counters"])
    assert json.dumps(dict(attempts=attempts,receipts=receipts),sort_keys=True)==frozen_data
    return exposure,verified,accepted,sha256_hex(frozen_data)


def select_route(arm,category,exposure,verified):
    if arm=="frozen":
        return "quick"
    scores=(exposure if arm=="exposure_only" else verified).get(category,{})
    if arm=="verified_with_links" and not any(scores.values()):
        scores=Counter()
        for neighbor,neighbor_scores in verified.items():
            if neighbor!=category and GROUP.get(neighbor)==GROUP.get(category):
                scores.update(neighbor_scores)
    return max(ROUTES,key=lambda route:scores.get(route,0))


def run_replay():
    exposure,verified,accepted,digest=fit_routing_scores(calibration())
    summary={}
    for arm in ARMS:
        by_window=defaultdict(Counter)
        for ident,window,category,expected in holdout():
            decision=select_route(arm,category,exposure,verified)
            c=by_window[window]
            c["n"]+=1
            c["correct"]+=int(decision==expected)
            c["needed_abstention_but_answered"]+=int(expected=="defer" and decision!="defer")
            c["modeled_cost_units"]+=COST[decision]
        summary[arm]={k:dict(v) for k,v in by_window.items()}
    return {"data":"hand-authored synthetic regimes; not live traffic or a measured model",
            "apply":False,"writes_live":False,"updates_weights":False,
            "holdout_cases":len(holdout()),"calibration_cases":len(calibration()),
            "admission_counters":dict(accepted),"calibration_digest":digest,"arms":summary}

# Compatibility for callers of the original downloaded fixture.
hx = sha256_hex
fit = fit_routing_scores
pick = select_route
simulate = run_replay

if __name__=="__main__":
    print(json.dumps(run_replay(), indent=2, sort_keys=True))
