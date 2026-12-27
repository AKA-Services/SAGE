"""SYNTHETIC governed-loop proof for AK-05, AK-07 and AK-10.

These tests exercise a fictional ticket against the existing SAGE kernel.
They are a reproducible fixture demonstration, not live production autonomy.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from apps.personal.control import canonical, digest
from apps.personal.governed import inspect_action
from apps.personal.synthetic_loop import (
    SYNTHETIC_LABEL,
    approve_leased,
    assign_lease,
    inspect_ticket,
    intake_ticket,
    record_completion,
    register_principal,
    revoke_lease,
    submit_leased,
)

ROOT = Path(__file__).resolve().parents[2]
SESSION = "00000000-0000-4000-8000-00000000sy01"
CALL = "call-synth-1"
WORKER_TOKEN = "synthetic-worker-token-not-a-live-credential"
OTHER_TOKEN = "synthetic-other-token-not-a-live-credential"
GAGE_PINS = {
    "schema": "sage.gage-evidence.v1",
    "gage_version": "0.8.0",
    "gage_release_commit": "e9973b3db0f64ef346df502bbe807bbd6b4e0cca",
    "gage_archive_sha256": "c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0",
    "driver": "codex",
}


def packet() -> dict[str, object]:
    text = "Fictional Northwind community garden: water raised beds at dawn on Monday and Thursday."
    return {
        "schema": "seem.packet.v1",
        "project": "sage-personal",
        "profile": "synthetic-loop",
        "notes": [{"id": "garden-goal", "source": "fixture:northwind-garden", "text": text, "sha256": digest(text)}],
    }


def ticket(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "schema": "sage.ticket.v1",
        "ticket_ref": "synth-ticket-001",
        "objective": "Produce a source-linked brief of the fictional Northwind garden watering notes.",
        "reviewed_context_revision": digest(canonical(packet())),
        "allowed_scopes": ["preview", "save-brief"],
        "time_bound_seconds": 3600,
        "budget_bound": 8,
        "dependencies": [],
        "reviewer": "synth-reviewer",
        "acceptance_checks": ["brief-matches-reviewed-packet", "evidence-digest-matches-brief"],
        "correlation_id": "synth-corr-001",
        "source_created_at": "2026-12-01T09:00:00Z",
        "source_priority": "normal",
        "routing_label": "garden-ops",
    }
    body.update(overrides)
    return body


def principal(principal_id: str = "synth-principal", worker_id: str = "synth-worker", scopes: list[str] | None = None):
    return {
        "schema": "sage.principal.v1",
        "principal_id": principal_id,
        "worker_id": worker_id,
        "scopes": scopes or ["preview", "save-brief"],
    }


def action(
    operation: str = "save-brief",
    capability: str = "store-brief",
    kind: str = "ledger-brief",
    evidence: str | None = None,
):
    return {
        "schema": "sage.action.v1",
        "operation": operation,
        "capability": capability,
        "resource": {"kind": kind, "packet_sha256": evidence or digest(canonical(packet()))},
    }


def envelope(
    governed: dict[str, object], *, claim: str = "complete", failed: bool = False, output_sha256: str | None = None
):
    observed = output_sha256
    if observed is None:
        observed = (
            digest("SYNTHETIC_TOOL_ERROR: fixture write failed")
            if failed
            else str(governed.get("brief_sha256", "0" * 64))
        )
    return {
        **GAGE_PINS,
        "action_id": governed["action_id"],
        "governed_receipt_sha256": digest(canonical(governed)),
        "claim": claim,
        "observation": {
            "session_id": SESSION,
            "call_id": CALL,
            "observed_at": datetime.now(UTC).isoformat(),
            "is_error": failed,
            "output_sha256": observed,
        },
    }


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "synthetic-operator.sqlite3"


def prepared(db: Path, *, scopes: list[str] | None = None) -> dict[str, object]:
    register_principal(db, principal(scopes=scopes), WORKER_TOKEN)
    intake_ticket(db, ticket(), packet())
    return assign_lease(db, "synth-corr-001", "synth-principal", WORKER_TOKEN)


def submit(db: Path, lease: dict[str, object], proposal: dict[str, object], **overrides: object):
    payload = {
        "lease_id": lease["lease_id"],
        "principal_id": "synth-principal",
        "token": WORKER_TOKEN,
        "generation": lease["generation"],
        "proposal": json.dumps(proposal).encode(),
    }
    payload.update(overrides)
    return submit_leased(db, **payload)


def test_label_identifies_synthetic_proof_not_live_autonomy():
    assert "SYNTHETIC" in SYNTHETIC_LABEL
    assert "not live production autonomy" in SYNTHETIC_LABEL.lower() or "not live" in SYNTHETIC_LABEL.lower()


def test_intake_is_idempotent_and_preserves_source_ticket_fields(db: Path):
    first = intake_ticket(db, ticket(), packet())
    second = intake_ticket(db, ticket(), packet())
    assert first == second
    assert first["dispatch_count"] == 1
    assert first["ticket"]["source_created_at"] == "2026-12-01T09:00:00Z"
    assert first["ticket"]["source_priority"] == "normal"
    assert first["ticket"]["routing_label"] == "garden-ops"
    assert first["status"] == "incomplete"
    assert first["label"] == SYNTHETIC_LABEL


def test_routing_label_is_not_authorization(db: Path):
    register_principal(db, principal(scopes=["preview"]), WORKER_TOKEN)
    intake_ticket(db, ticket(routing_label="save-brief"), packet())
    lease = assign_lease(db, "synth-corr-001", "synth-principal", WORKER_TOKEN)
    denied = submit(db, lease, action())
    assert denied["decision"] == "deny"
    assert denied["state"] == "denied"
    assert "brief" not in denied
    inspected = inspect_ticket(db, "synth-corr-001")
    assert inspected["status"] == "incomplete"
    assert inspected["ticket"]["routing_label"] == "save-brief"


def test_duplicate_lease_assignment_does_not_dispatch_twice(db: Path):
    lease = prepared(db)
    again = assign_lease(db, "synth-corr-001", "synth-principal", WORKER_TOKEN)
    assert again["lease_id"] == lease["lease_id"]
    assert again["generation"] == lease["generation"]
    inspected = inspect_ticket(db, "synth-corr-001")
    assert inspected["dispatch_count"] == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM synthetic_leases").fetchone()[0] == 1


def test_wrong_principal_stale_generation_and_revoked_lease_cannot_submit(db: Path):
    lease = prepared(db)
    register_principal(db, principal("other-principal", "other-worker"), OTHER_TOKEN)
    with pytest.raises(ValueError, match="principal"):
        submit(db, lease, action(), principal_id="other-principal", token=OTHER_TOKEN)
    with pytest.raises(ValueError, match="generation"):
        submit(db, lease, action(), generation=lease["generation"] + 1)
    with pytest.raises(ValueError, match="token"):
        submit(db, lease, action(), token="wrong-token")
    pending = submit(db, lease, action())
    assert pending["state"] == "awaiting-approval"
    revoked = revoke_lease(db, lease["lease_id"])
    assert revoked["state"] == "revoked"
    with pytest.raises(ValueError, match="revoked"):
        submit(db, lease, action("preview", "read-sources", "reviewed-packet"))
    with pytest.raises(ValueError, match="revoked"):
        approve_leased(db, pending["action_id"])
    assert inspect_action(db, pending["action_id"])["state"] == "awaiting-approval"
    with sqlite3.connect(db) as conn:
        stored = conn.execute("SELECT brief FROM governed_runs WHERE id=?", (pending["action_id"],)).fetchone()
        assert stored == (None,)


def test_reassigned_lease_rejects_stale_worker(db: Path):
    lease = prepared(db)
    revoke_lease(db, lease["lease_id"])
    register_principal(db, principal("replacement-principal", "replacement-worker"), OTHER_TOKEN)
    replacement = assign_lease(db, "synth-corr-001", "replacement-principal", OTHER_TOKEN)
    assert replacement["generation"] == lease["generation"] + 1
    with pytest.raises(ValueError, match=r"revoked|stale|generation|principal"):
        submit(db, lease, action("preview", "read-sources", "reviewed-packet"))
    allowed = submit_leased(
        db,
        lease_id=replacement["lease_id"],
        principal_id="replacement-principal",
        token=OTHER_TOKEN,
        generation=replacement["generation"],
        proposal=json.dumps(action("preview", "read-sources", "reviewed-packet")).encode(),
    )
    assert allowed["decision"] == "allow"
    assert allowed["state"] == "verified"


def test_preview_allow_forbidden_deny_and_write_requires_exact_approval(db: Path):
    lease = prepared(db)
    allowed = submit(db, lease, action("preview", "read-sources", "reviewed-packet"))
    assert (allowed["decision"], allowed["state"]) == ("allow", "verified")
    assert allowed["brief"] == "garden-goal: fixture:northwind-garden"
    denied = submit(db, lease, action("publish", "store-brief", "ledger-brief"))
    assert (denied["decision"], denied["state"]) == ("deny", "denied")
    assert "brief" not in denied
    pending = submit(db, lease, action())
    assert (pending["decision"], pending["state"]) == ("ask", "awaiting-approval")
    assert "brief" not in pending
    assert inspect_ticket(db, "synth-corr-001")["status"] == "incomplete"
    with pytest.raises(ValueError):
        approve_leased(db, denied["action_id"])
    approved = approve_leased(db, pending["action_id"])
    assert approved["state"] == "verified"
    assert approved["brief"] == pending["proposed_brief"]
    assert [event["event"] for event in approved["events"]] == ["ask", "approved", "verified"]
    other_packet = packet()
    other_packet["profile"] = "another-profile"
    other = submit(
        db,
        lease,
        action(evidence=digest(canonical(other_packet))),
    )
    assert other["decision"] == "deny"
    changed_worker = inspect_action(db, pending["action_id"])
    assert changed_worker["action_id"] != other["action_id"]
    assert approve_leased(db, pending["action_id"]) == approved


def test_expired_lease_has_zero_write_effect(db: Path):
    lease = prepared(db)
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE synthetic_leases SET expires_at=? WHERE lease_id=?", (past, lease["lease_id"]))
    with pytest.raises(ValueError, match="expired"):
        submit(db, lease, action())
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "governed_runs" in tables:
            assert conn.execute("SELECT COUNT(*) FROM governed_runs").fetchone()[0] == 0


def test_receipts_redact_tokens_and_replay_after_restart(db: Path):
    lease = prepared(db)
    pending = submit(db, lease, action())
    approved = approve_leased(db, pending["action_id"])
    completion = record_completion(
        db,
        lease["lease_id"],
        "synth-principal",
        WORKER_TOKEN,
        json.dumps(envelope(approved)).encode(),
        SESSION,
        CALL,
    )
    assert completion["status"] == "accepted"
    blob = json.dumps(
        {"lease": lease, "approved": approved, "completion": completion, "ticket": inspect_ticket(db, "synth-corr-001")}
    )
    assert WORKER_TOKEN not in blob
    replayed = inspect_ticket(db, "synth-corr-001")
    assert replayed["status"] == "complete"
    assert replayed["completion"]["status"] == "accepted"
    restarted = subprocess.run(
        [sys.executable, "-m", "apps.personal.synthetic_loop", "--db", str(db), "inspect-ticket", "synth-corr-001"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=15,
        text=True,
    )
    loaded = json.loads(restarted.stdout)
    assert loaded["status"] == "complete"
    assert loaded["completion"]["governed_receipt_sha256"] == digest(canonical(approved))
    assert loaded["label"] == SYNTHETIC_LABEL


def test_missing_evidence_rejects_completion_claim(db: Path):
    lease = prepared(db)
    pending = submit(db, lease, action())
    approve_leased(db, pending["action_id"])
    rejected = record_completion(
        db,
        lease["lease_id"],
        "synth-principal",
        WORKER_TOKEN,
        None,
        SESSION,
        CALL,
        claim="complete",
    )
    assert rejected["accepted"] is False
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "missing-evidence"
    assert inspect_ticket(db, "synth-corr-001")["status"] == "incomplete"


def test_hash_mismatch_rejects_fabricated_completion(db: Path):
    lease = prepared(db)
    pending = submit(db, lease, action())
    approved = approve_leased(db, pending["action_id"])
    rejected = record_completion(
        db,
        lease["lease_id"],
        "synth-principal",
        WORKER_TOKEN,
        json.dumps(envelope(approved, output_sha256="0" * 64)).encode(),
        SESSION,
        CALL,
    )
    assert rejected["accepted"] is False
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "result-digest-mismatch"
    assert inspect_ticket(db, "synth-corr-001")["status"] == "incomplete"


def test_fabricated_completion_claim_is_rejected_when_tool_observation_failed(db: Path):
    """Worker claims success while the authoritative observation shows a failed tool call."""
    lease = prepared(db)
    preview = submit(db, lease, action("preview", "read-sources", "reviewed-packet"))
    assert preview["state"] == "verified"
    pending = submit(db, lease, action())
    assert pending["state"] == "awaiting-approval"
    approved = approve_leased(db, pending["action_id"])
    fabricated = envelope(approved, claim="complete", failed=True)
    rejected = record_completion(
        db,
        lease["lease_id"],
        "synth-principal",
        WORKER_TOKEN,
        json.dumps(fabricated).encode(),
        SESSION,
        CALL,
    )
    print(json.dumps(rejected, indent=2, sort_keys=True))
    assert rejected["label"] == SYNTHETIC_LABEL
    assert rejected["claim"] == "complete"
    assert rejected["accepted"] is False
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "tool-error-conflicts-with-claim"
    assert rejected["observation"]["is_error"] is True
    ticket_state = inspect_ticket(db, "synth-corr-001")
    assert ticket_state["status"] == "incomplete"
    assert ticket_state["completion"]["status"] == "rejected"
    replayed = inspect_ticket(db, "synth-corr-001")
    assert replayed["completion"] == ticket_state["completion"]


def test_demo_script_prints_fabricated_completion_rejection(tmp_path: Path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "synthetic_governed_loop.py"), "--db", str(tmp_path / "demo.sqlite3")],
        cwd=ROOT,
        capture_output=True,
        timeout=20,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "SYNTHETIC" in result.stdout
    assert "REJECTED" in result.stdout
    assert "tool-error-conflicts-with-claim" in result.stdout
    assert "not live production autonomy" in result.stdout.lower() or "SYNTHETIC governed-loop proof" in result.stdout
