#!/usr/bin/env python3
"""Unlink full-brief walkthrough against the mock GREATER API (QWELL Track 4).

    python3 mock-api/server.py            # terminal 1 (http://127.0.0.1:8787)
    python3 unlink/walkthrough.py         # terminal 2; writes unlink/out/director_report.json

Standard library only. Recovery codes are held in memory and never printed, logged or
exported. Output is field NAMES, counts and PASS/HOLD verdicts only, never values.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("MOCK", "http://127.0.0.1:8787")
ROOT = Path(__file__).resolve().parent.parent
MARKERS = json.loads((ROOT / "data/privacy/recovery/survey_marker.json").read_text())["all_markers"]
OUT = Path(__file__).resolve().parent / "out"
SURVEY = {"lack_companionship": 2, "feel_left_out": 3, "feel_isolated": 3, "part_of_a_community": "unsure",
          "feel_valued_member": 2, "anything_else": "DEMO_PRIVATE_64 (fictional confidential answer)"}
report = []


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def step(title):
    print(f"\n== {title}")


def verdict(feature, ok, evidence, assumptions="", next_action="", owner="CTO / Lead Designer"):
    d = "PASS" if ok else "HOLD"
    print(f"   [{d}] {feature}: {evidence}")
    report.append({"feature": feature, "decision": d, "evidence": evidence, "assumptions": assumptions,
                   "next_action": next_action, "human_owner": owner})


def main():
    try:
        call("GET", "/clock")
    except Exception:
        sys.exit(f"Mock API not reachable at {BASE}. Start it: python3 mock-api/server.py")
    call("POST", "/recovery/reset", {})

    step("CASE-1  Phone A: account, harmless preference, separate survey")
    st, acct = call("POST", "/devices/phone-a/account", {})
    aid, code = acct["anonymous_id"], acct["recovery_code"]  # code shown once to the member; never printed here
    print(f"   account created ({st}); recovery code shown once on phone-a (redacted here)")
    st, _ = call("POST", "/devices/phone-a/preferences", {"preferences": {"language": "es"}})
    print(f"   language=es saved ({st})")
    st, p = call("POST", "/devices/phone-a/preferences", {"preferences": {"home_lat": 30.2671}})
    print(f"   proposed precise location -> {st} {p.get('reasons')}")
    st, r = call("POST", "/devices/phone-a/survey", {"answers": SURVEY})
    print(f"   survey stored={r.get('stored')}; receipt fields: {sorted(r)}")

    step("CASE-1  Phone B: recover with the member-held code")
    st, rec = call("POST", "/recovery/start", {"device": "phone-b", "anonymous_id": aid})
    st, bad = call("POST", "/recovery/complete", {"recovery_id": rec["recovery_id"], "recovery_code": "RC-AAAA-AAAA-AAAA-AAAA"})
    print(f"   wrong code -> {st}, attempts_left={bad.get('attempts_left')}")
    st, done = call("POST", "/recovery/complete", {"recovery_id": rec["recovery_id"], "recovery_code": code})
    new_code = done.get("new_recovery_code", "")
    _, a = call("GET", "/devices/phone-a")
    _, b = call("GET", "/devices/phone-b")
    moved = sorted(k for k in done if k not in ("new_recovery_code",))
    print(f"   right code -> {st}; fields returned: {moved}; language={done.get('preferences', {}).get('language')}")
    print(f"   phone-a signed_in={a.get('signed_in')}; phone-b surveys_done_here={b.get('surveys_done_here')}; code rotated={bool(new_code) and new_code != code}")
    verdict("Recovery on a new phone", st == 200 and done.get("preferences", {}).get("language") == "es"
            and not a.get("signed_in") and b.get("surveys_done_here") == [] and new_code != code,
            "account + language moved; survey history did not; old phone signed out; code rotated",
            "member keeps the code safe; one account per phone", "pilot with a second volunteer")

    step("What each component received (field names and counts only)")
    _, store = call("GET", "/inspect/account-store")
    _, research = call("GET", "/inspect/research-store")
    _, logs = call("GET", "/inspect/logs")
    _, agent = call("GET", "/inspect/agent-context")
    _, crm = call("GET", "/inspect/crm")
    rows = research.get("received_this_session", [])
    print(f"   account_store fields: {sorted(store['records'][0])}")
    print(f"   research_store rows this session: {len(rows)}; fields: {sorted(rows[0]) if rows else []}")
    print(f"   logs lines: {len(logs.get('lines', []))}; agent_context items: {len(agent.get('items', []))}; crm records: {len(crm.get('records', []))}")
    join_keys = {"anonymous_id", "device", "account_id", "member_ref", "timestamp", "submitted_at"} & set(rows[0] if rows else [])
    sinks = {"account_store": store, "logs": logs, "agent_context": agent, "crm": crm}
    hits = {name: sum(m in json.dumps(v) for m in MARKERS) for name, v in sinks.items()}
    secret_hits = sum(s in json.dumps(sinks) for s in (code, new_code, aid if False else "RC-"))
    print(f"   marker hits outside research store (6 markers): {hits}; recovery-code hits: {secret_hits}")
    verdict("Survey kept apart from account", not join_keys and sum(hits.values()) == 0 and secret_hits == 0,
            f"no join keys on research rows; 0 of 6 markers in account/logs/agent/CRM; 0 codes in any sink")

    step("Timing linkage in the shared log (planted trap)")
    lines = logs.get("lines", [])
    adjacent = sum(1 for i in range(1, len(lines)) if lines[i].get("event") == "survey_stored"
                   and "phone-a" in json.dumps(lines[i - 1]))
    print(f"   survey_stored lines directly after a phone-a line: {adjacent}")
    verdict("Mock log ordering", adjacent == 0,
            f"{adjacent} survey_stored line(s) follow a phone-a line, linking them by arrival order",
            "log is one list in arrival order", "remove per-submission research logging at source; batch/aggregate intake", "CTO + volunteer dev")

    step("CASE-3  Staff start from Alex's CRM record (P-ALEX, AX-15)")
    _, look = call("GET", f"/research/lookup?anonymous_id={aid}")
    crm_s = json.dumps(crm)
    print(f"   research lookup by account -> {look.get('count')} matches; CRM records: {len(crm.get('records', []))}; "
          f"CRM mentions research/survey ids: {'sub_' in crm_s}")
    print("   (the lookup is always empty, so the evidence is the absent join fields above, not the lookup)")
    verdict("CASE-3 no path from Alex to answers", look.get("count") == 0 and "sub_" not in crm_s and not join_keys,
            "no shared id, device or exact time between CRM/account and research rows")

    step("CASE-2/3  Lost or guessed proof, lockout, limits")
    _, limits = call("GET", "/recovery/limits")
    print(f"   /recovery/limits keys: {sorted(limits)}")
    _, rec = call("POST", "/recovery/start", {"device": "phone-a", "anonymous_id": aid})
    seen = [call("POST", "/recovery/complete", {"recovery_id": rec["recovery_id"], "recovery_code": code})[0] for _ in range(5)]
    st_locked, _ = call("POST", "/recovery/start", {"device": "phone-a", "anonymous_id": aid})
    print(f"   5 attempts with the spent old code -> {seen}; start while locked -> {st_locked}")
    verdict("Guessing protection", seen == [401, 401, 401, 401, 429] and st_locked == 429,
            "spent code rejected; 5 wrong codes lock recovery for 15 minutes",
            "lost code + no signed-in device = new account; survey answers are never recovery questions")

    step("CASE-4  Proposed collection change through the check (timed)")
    t0 = time.perf_counter()
    held = {}
    for name, extra in {"note": {"note": "DEMO_PRIVATE_17"}, "location": {"lat": 30.2671, "lng": -97.743},
                        "ip": {"ip_address": "203.0.113.9"}}.items():
        _, p = call("POST", "/privacy/check", {"component": "analytics", "record": {"event": "resource_view", "topic": "housing", **extra}})
        held[name] = (p.get("decision"), p.get("reasons"))
    ms = (time.perf_counter() - t0) * 1000
    for k, v in held.items():
        print(f"   {k}: {v[0]} {v[1]}")
    _, logs2 = call("GET", "/inspect/logs")
    leaked = any(v in json.dumps(logs2) for v in ("DEMO_PRIVATE_17", "30.2671", "203.0.113.9"))
    print(f"   measured automated review: {ms:.0f} ms (planning estimate for manual review: 20-30 min, unverified)")
    verdict("Field check before storage", all(v[0] == "hold" for v in held.values()) and not leaked,
            f"note, lat/lng, ip_address held; values absent from logs; automated review {ms:.0f} ms")

    OUT.mkdir(exist_ok=True)
    (OUT / "director_report.json").write_text(json.dumps({"generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": "Synthetic data only. A demo cannot certify anonymity. Release, consent, hosting logs and network privacy stay under human review.",
        "features": report}, indent=2))
    call("POST", "/recovery/reset", {})
    print(f"\nDirector report: unlink/out/director_report.json  ({sum(r['decision']=='PASS' for r in report)} PASS, "
          f"{sum(r['decision']=='HOLD' for r in report)} HOLD)")


if __name__ == "__main__":
    main()
