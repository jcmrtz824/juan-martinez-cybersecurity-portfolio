"""Validate deliberately minimal, public-safe OpenClaw status reports.

Validation does not attest that the source host or broker is healthy.
Never feed this validator credentials, logs, order details or account IDs.
"""
import argparse
import datetime as dt
import json
import re
from pathlib import Path

SCHEMA_VERSION = 1
FIELDS = {
    "schema_version", "observed_at", "environment", "readiness",
    "authorization", "orb", "scanner", "runtime", "reconciliation",
    "blockers",
}
STATES = {"ok", "degraded", "blocked", "unknown"}
HEALTH_FIELDS = ("readiness", "authorization", "orb", "scanner", "runtime", "reconciliation")
# These codes describe uncertainty about one component, not a confirmed failure.
COMPONENT_BLOCKERS = {
    "readiness_unverified": "readiness",
    "authorization_unverified": "authorization",
    "orb_unverified": "orb",
    "scanner_stale": "scanner",
    "scanner_unverified": "scanner",
    "runtime_unverified": "runtime",
    "reconciliation_unverified": "reconciliation",
}
MAX_AGE_SECONDS = 15 * 60


def validate(document, now=None):
    if not isinstance(document, dict) or set(document) != FIELDS:
        raise ValueError("Unexpected or missing fields (fail closed)")
    if type(document["schema_version"]) is not int or document["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Invalid schema version")
    if type(document["environment"]) is not str or document["environment"] not in {"paper", "unknown"}:
        raise ValueError("Only paper or unknown environments may be published")
    for field in HEALTH_FIELDS:
        if type(document[field]) is not str or document[field] not in STATES:
            raise ValueError("Invalid status: " + field)
    if not isinstance(document["blockers"], list) or len(document["blockers"]) > 10:
        raise ValueError("Invalid blockers")
    # Fixed codes only; never permit free-form logs or secret-bearing messages.
    allowed = set(COMPONENT_BLOCKERS) | {"paper_endpoint_unverified", "telemetry_unavailable"}
    if any(type(b) is not str or b not in allowed for b in document["blockers"]):
        raise ValueError("Unapproved blocker code")
    timestamp = document["observed_at"]
    if type(timestamp) is not str or re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T"
        r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?Z",
        timestamp,
    ) is None:
        raise ValueError("Timestamp must be UTC ISO-8601 with Z")
    try:
        observed = dt.datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError("Invalid timestamp") from exc
    now = now or dt.datetime.now(dt.timezone.utc)
    age = (now - observed).total_seconds()
    if age < -60 or age > MAX_AGE_SECONDS:
        raise ValueError("Stale or future observation")
    if document["environment"] != "paper" and document["authorization"] == "ok":
        raise ValueError("Cannot claim authorized outside confirmed paper environment")
    blockers = set(document["blockers"])
    for code, field in COMPONENT_BLOCKERS.items():
        if code in blockers and document[field] == "ok":
            raise ValueError(code + " contradicts ok status: " + field)
    # This unscoped code applies to the whole snapshot. Use a component code
    # for partial telemetry gaps. Preserve unknown/degraded/blocked as supplied.
    if "telemetry_unavailable" in blockers and any(
        document[field] == "ok" for field in HEALTH_FIELDS
    ):
        raise ValueError("telemetry_unavailable contradicts ok status")
    if "paper_endpoint_unverified" in blockers and document["environment"] != "unknown":
        raise ValueError("paper_endpoint_unverified requires unknown environment")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
        validate(payload)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(1, "REJECTED: " + str(exc) + "\n")
    print("VALID: format, allowlist, freshness, and consistency only; runtime health NOT independently proven")


if __name__ == "__main__":
    main()
