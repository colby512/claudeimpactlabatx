#!/usr/bin/env python3
"""Unlink: local privacy check for GREATER analytics events (QWELL Track 4).

Python 3.9+, standard library only. Run from the repo root:

    python3 unlink/privacy_check.py                                  # the brief's two cases
    python3 tools/score_privacy_check.py unlink/privacy_check.py     # official scorer

Design: an allowlist. Each approved field maps to the only values it may hold. Anything
else rejects the WHOLE event before anything is stored or logged. Rejection messages name
the field and never repeat its value, so they are safe to log. Unknown field NAMES are only
echoed if they are plain identifiers (a key could itself carry private text).
To reuse for a new feature, call make_check() with that feature's allowlist.
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "out"
ANALYTICS_PATH = OUT_DIR / "analytics.jsonl"
LOG_PATH = OUT_DIR / "app.log"
LOG_PATHS = ["out/analytics.jsonl", "out/app.log"]  # read by tools/score_privacy_check.py

# The brief's fixture: exactly two fields, exactly their sample values.
RESOURCE_VIEW = {"event": {"resource_view"}, "topic": {"housing"}}

_SAFE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _name(key) -> str:
    return key if isinstance(key, str) and _SAFE_NAME.match(key) else "<unrecognized>"


def make_check(allowed: dict):
    def check(event) -> tuple:
        if not isinstance(event, dict):
            return False, "Event must be a JSON object"
        for key in event:
            if key not in allowed:
                return False, f"Unexpected field: {_name(key)}"
        for key, values in allowed.items():
            if key not in event:
                return False, f"Missing field: {key}"
            if not isinstance(event[key], str) or event[key] not in values:
                return False, f"Value not allowed for field: {key}"
        return True, "ok"
    return check


check = make_check(RESOURCE_VIEW)


def collect(event, check_fn=check) -> tuple:
    """The only path to storage: check first, then write the analytics row and a log line."""
    ok, reason = check_fn(event)
    OUT_DIR.mkdir(exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        if ok:
            with ANALYTICS_PATH.open("a", encoding="utf-8") as rows:
                rows.write(json.dumps(event, sort_keys=True) + "\n")
            log.write("accepted analytics event\n")
        else:
            log.write(f"rejected analytics event: {reason}\n")  # reason never holds a value
    return ok, reason


def demo() -> int:
    for p in (ANALYTICS_PATH, LOG_PATH):
        if p.exists():
            p.unlink()
    marker = "DEMO_PRIVATE_17"
    approved = {"event": "resource_view", "topic": "housing"}
    print("1) approved event      ->", collect(dict(approved)))
    print("   analytics record    ->", ANALYTICS_PATH.read_text().strip())
    print("2) event + note        ->", collect(dict(approved, note=marker)))
    rows = ANALYTICS_PATH.read_text().splitlines()
    leaks = sum(marker in p.read_text() for p in (ANALYTICS_PATH, LOG_PATH))
    print(f"3) analytics rows: {len(rows)} | files containing {marker}: {leaks}")
    ok = len(rows) == 1 and leaks == 0
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(demo())
