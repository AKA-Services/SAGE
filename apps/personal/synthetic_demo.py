"""Reproduce the SYNTHETIC governed-loop proof on a fictional ticket."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .control import canonical, digest
from .synthetic_loop import (
    SYNTHETIC_LABEL,
    approve_leased,
    assign_lease,
    inspect_ticket,
    intake_ticket,
    record_completion,
    register_principal,
    submit_leased,
)

ROOT = Path(__file__).resolve().parents[2]
PACKET_PATH = ROOT / "tests/fixtures/synthetic-loop/packet.json"
TOKEN = "synthetic-worker-token-not-a-live-credential"
SESSION = "00000000-0000-4000-8000-00000000sy01"
CALL_OK = "call-synth-ok"
CALL_FAIL = "call-synth-fail"
GAGE_PINS = {
    "schema": "sage.gage-evidence.v1",
    "gage_version": "0.8.0",
    "gage_release_commit": "e9973b3db0f64ef346df502bbe807bbd6b4e0cca",
    "gage_archive_sha256": "c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0",
    "driver": "codex",
}


def packet() -> dict[str, object]:
    return json.loads(PACKET_PATH.read_text(encoding="utf-8"))


def ticket(correlation_id: str, ticket_ref: str) -> dict[str, object]:
    return {
        "schema": "sage.ticket.v1",
        "ticket_ref": ticket_ref,
        "objective": "Produce a source-linked brief of the fictional Northwind garden watering notes.",
        "reviewed_context_revision": digest(canonical(packet())),
        "allowed_scopes": ["preview", "save-brief"],
        "time_bound_seconds": 3600,
        "budget_bound": 8,
        "dependencies": [],
        "reviewer": "synth-reviewer",
        "acceptance_checks": ["brief-matches-reviewed-packet", "evidence-digest-matches-brief"],
        "correlation_id": correlation_id,
        "source_created_at": "2026-12-01T09:00:00Z",
        "source_priority": "normal",
        "routing_label": "garden-ops",
    }


def principal() -> dict[str, object]:
    return {
        "schema": "sage.principal.v1",
        "principal_id": "synth-principal",
        "worker_id": "synth-worker",
        "scopes": ["preview", "save-brief"],
    }


def action(operation: str, capability: str, kind: str) -> dict[str, object]:
    return {
        "schema": "sage.action.v1",
        "operation": operation,
        "capability": capability,
        "resource": {"kind": kind, "packet_sha256": digest(canonical(packet()))},
    }


def envelope(governed: dict[str, object], call_id: str, *, failed: bool) -> dict[str, object]:
    output = digest("SYNTHETIC_TOOL_ERROR: fixture write failed") if failed else str(governed["brief_sha256"])
    return {
        **GAGE_PINS,
        "action_id": governed["action_id"],
        "governed_receipt_sha256": digest(canonical(governed)),
        "claim": "complete",
        "observation": {
            "session_id": SESSION,
            "call_id": call_id,
            "observed_at": datetime.now(UTC).isoformat(),
            "is_error": failed,
            "output_sha256": output,
        },
    }


def run_ticket(db: Path, correlation_id: str, ticket_ref: str, *, fabricate: bool) -> dict[str, object]:
    intake_ticket(db, ticket(correlation_id, ticket_ref), packet())
    lease = assign_lease(db, correlation_id, "synth-principal", TOKEN)
    preview = submit_leased(
        db,
        str(lease["lease_id"]),
        "synth-principal",
        TOKEN,
        int(lease["generation"]),
        json.dumps(action("preview", "read-sources", "reviewed-packet")).encode(),
    )
    denied = submit_leased(
        db,
        str(lease["lease_id"]),
        "synth-principal",
        TOKEN,
        int(lease["generation"]),
        json.dumps(action("publish", "store-brief", "ledger-brief")).encode(),
    )
    pending = submit_leased(
        db,
        str(lease["lease_id"]),
        "synth-principal",
        TOKEN,
        int(lease["generation"]),
        json.dumps(action("save-brief", "store-brief", "ledger-brief")).encode(),
    )
    paused = inspect_ticket(db, correlation_id)
    approved = approve_leased(db, str(pending["action_id"]))
    call_id = CALL_FAIL if fabricate else CALL_OK
    completion = record_completion(
        db,
        str(lease["lease_id"]),
        "synth-principal",
        TOKEN,
        json.dumps(envelope(approved, call_id, failed=fabricate)).encode(),
        SESSION,
        call_id,
    )
    return {
        "ticket": inspect_ticket(db, correlation_id),
        "preview": {"decision": preview["decision"], "state": preview["state"]},
        "forbidden": {"decision": denied["decision"], "state": denied["state"], "brief_present": "brief" in denied},
        "paused": {"decision": pending["decision"], "state": pending["state"], "ticket_status": paused["status"]},
        "approved": {"state": approved["state"], "brief_sha256": approved["brief_sha256"]},
        "completion": completion,
    }


def run_demo(db: Path) -> tuple[dict[str, object], int]:
    register_principal(db, principal(), TOKEN)
    verified = run_ticket(db, "synth-corr-001", "synth-ticket-001", fabricate=False)
    fabricated = run_ticket(db, "synth-corr-002", "synth-ticket-002", fabricate=True)
    report = {
        "label": SYNTHETIC_LABEL,
        "disclaimer": (
            "This is a reproducible SYNTHETIC governed-loop proof on a fictional ticket. "
            "It is not live production autonomy, not a supervised live Gage run, and not a production capability claim."
        ),
        "verified_completion": verified,
        "fabricated_completion": fabricated,
    }
    rejected = fabricated["completion"]
    ok = (
        verified["completion"]["status"] == "accepted"
        and rejected["status"] == "rejected"
        and rejected["reason"] == "tool-error-conflicts-with-claim"
    )
    return report, 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    temporary = None
    db = args.db
    if db is None:
        temporary = tempfile.TemporaryDirectory()
        db = Path(temporary.name) / "synthetic-loop.sqlite3"
    report, code = run_demo(db)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    rejected = report["fabricated_completion"]["completion"]
    print()
    print("FABRICATED COMPLETION CLAIM: REJECTED")
    print(f"status={rejected['status']} accepted={rejected['accepted']} reason={rejected['reason']}")
    del temporary
    return code


if __name__ == "__main__":
    sys.exit(main())
