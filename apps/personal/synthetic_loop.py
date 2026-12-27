"""SYNTHETIC governed-loop proof over the existing personal SAGE kernel.

This module binds a fictional ticket, a scoped principal and a unique lease to
the existing preview/allow, ask/approve and deny path, then verifies completion
against an operator-projected Gage observation. It is a reproducible fixture
demonstration, not live production autonomy.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import Field, StringConstraints, ValidationError

from .control import Identifier, Packet, canonical, digest, ledger
from .gage_evidence import MAX_EVIDENCE_BYTES, evidence_receipt, load_records, record_evidence
from .governed import (
    MAX_PACKET_BYTES,
    MAX_SUBMISSION_BYTES,
    Contract,
    Decision,
    Sha256,
    approve_action,
    submit,
)
from .governed import receipt as governed_receipt

POLICY = "personal.synthetic-loop.v1"
SYNTHETIC_LABEL = "SYNTHETIC governed-loop proof — not live production autonomy"
Scope = Literal["preview", "save-brief"]
IsoTime = Annotated[str, StringConstraints(min_length=20, max_length=40)]


class Ticket(Contract):
    version: Literal["sage.ticket.v1"] = Field(alias="schema")
    ticket_ref: Identifier
    objective: str = Field(min_length=1, max_length=512)
    reviewed_context_revision: Sha256
    allowed_scopes: list[Scope] = Field(min_length=1, max_length=2)
    time_bound_seconds: int = Field(ge=1, le=86400)
    budget_bound: int = Field(ge=1, le=32)
    dependencies: list[Identifier] = Field(max_length=8)
    reviewer: Identifier
    acceptance_checks: list[str] = Field(min_length=1, max_length=8)
    correlation_id: Identifier
    source_created_at: IsoTime
    source_priority: Identifier
    routing_label: Identifier


class Principal(Contract):
    version: Literal["sage.principal.v1"] = Field(alias="schema")
    principal_id: Identifier
    worker_id: Identifier
    scopes: list[Scope] = Field(min_length=1, max_length=2)


def now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp lacks a timezone")
    return parsed.astimezone(UTC)


def ensure_schema(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS synthetic_principals (
        principal_id TEXT PRIMARY KEY, worker_id TEXT NOT NULL,
        scopes TEXT NOT NULL, token_sha256 TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS synthetic_tickets (
        correlation_id TEXT PRIMARY KEY, ticket_ref TEXT NOT NULL UNIQUE,
        ticket TEXT NOT NULL, packet TEXT NOT NULL, dispatch_count INTEGER NOT NULL,
        status TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS synthetic_leases (
        lease_id TEXT PRIMARY KEY, correlation_id TEXT NOT NULL,
        principal_id TEXT NOT NULL, worker_id TEXT NOT NULL, task_id TEXT NOT NULL,
        generation INTEGER NOT NULL, state TEXT NOT NULL,
        issued_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        submissions INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS synthetic_submissions (
        seq INTEGER PRIMARY KEY, lease_id TEXT NOT NULL, action_id TEXT NOT NULL,
        operation TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS synthetic_completions (
        correlation_id TEXT PRIMARY KEY, receipt TEXT NOT NULL, receipt_sha256 TEXT NOT NULL)""")


def public_principal(row: sqlite3.Row) -> dict[str, object]:
    return {
        "schema": "sage.principal.v1",
        "principal_id": row["principal_id"],
        "worker_id": row["worker_id"],
        "scopes": json.loads(row["scopes"]),
    }


def authenticate(db: sqlite3.Connection, principal_id: str, token: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM synthetic_principals WHERE principal_id=?", (principal_id,)).fetchone()
    if row is None:
        raise ValueError("unknown principal")
    if row["token_sha256"] != digest(token):
        raise ValueError("principal token mismatch")
    return row


def load_ticket(db: sqlite3.Connection, correlation_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM synthetic_tickets WHERE correlation_id=?", (correlation_id,)).fetchone()
    if row is None:
        raise ValueError("unknown ticket")
    stored = Ticket.model_validate_json(row["ticket"])
    packet = Packet.model_validate_json(row["packet"])
    packet_json = canonical(packet.model_dump(by_alias=True))
    if (
        digest(packet_json) != stored.reviewed_context_revision
        or digest(row["packet"]) != stored.reviewed_context_revision
    ):
        raise ValueError("stored ticket evidence digest mismatch")
    return row


def lease_row(db: sqlite3.Connection, lease_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM synthetic_leases WHERE lease_id=?", (lease_id,)).fetchone()
    if row is None:
        raise ValueError("unknown lease")
    return row


def active_lease(db: sqlite3.Connection, correlation_id: str) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM synthetic_leases WHERE correlation_id=? AND state='active' ORDER BY generation DESC",
        (correlation_id,),
    ).fetchone()


def refresh_lease(db: sqlite3.Connection, row: sqlite3.Row) -> sqlite3.Row:
    if row["state"] == "active" and parse_time(row["expires_at"]) <= now():
        db.execute("UPDATE synthetic_leases SET state='expired' WHERE lease_id=?", (row["lease_id"],))
        row = lease_row(db, row["lease_id"])
    return row


def public_lease(row: sqlite3.Row) -> dict[str, object]:
    return {
        "schema": "sage.lease.v1",
        "policy": POLICY,
        "label": SYNTHETIC_LABEL,
        "lease_id": row["lease_id"],
        "correlation_id": row["correlation_id"],
        "principal_id": row["principal_id"],
        "worker_id": row["worker_id"],
        "task_id": row["task_id"],
        "generation": row["generation"],
        "state": row["state"],
        "issued_at": row["issued_at"],
        "expires_at": row["expires_at"],
    }


def ticket_receipt(db: sqlite3.Connection, correlation_id: str) -> dict[str, object]:
    row = load_ticket(db, correlation_id)
    ticket = Ticket.model_validate_json(row["ticket"])
    lease = active_lease(db, correlation_id)
    if lease is None:
        lease = db.execute(
            "SELECT * FROM synthetic_leases WHERE correlation_id=? ORDER BY generation DESC",
            (correlation_id,),
        ).fetchone()
    if lease is not None:
        lease = refresh_lease(db, lease)
    completion = db.execute("SELECT * FROM synthetic_completions WHERE correlation_id=?", (correlation_id,)).fetchone()
    completion_receipt = None
    if completion is not None:
        if completion["receipt_sha256"] != digest(canonical([POLICY, correlation_id, completion["receipt"]])):
            raise ValueError("stored completion receipt failed verification")
        completion_receipt = json.loads(completion["receipt"])
        if completion_receipt.get("status") == "accepted":
            action_id = completion_receipt["action_id"]
            evidence = evidence_receipt(*load_records(db, action_id))
            if evidence["status"] != "accepted":
                raise ValueError("stored completion conflicts with evidence")
    status = "complete" if completion_receipt and completion_receipt.get("status") == "accepted" else "incomplete"
    if row["status"] != status:
        db.execute("UPDATE synthetic_tickets SET status=? WHERE correlation_id=?", (status, correlation_id))
    result: dict[str, object] = {
        "schema": "sage.synthetic-ticket-receipt.v1",
        "policy": POLICY,
        "label": SYNTHETIC_LABEL,
        "ticket": ticket.model_dump(by_alias=True),
        "correlation_id": correlation_id,
        "dispatch_count": row["dispatch_count"],
        "status": status,
        "routing_label_is_authorization": False,
    }
    if lease is not None:
        result["lease"] = public_lease(lease)
    if completion_receipt is not None:
        result["completion"] = completion_receipt
    return result


def register_principal(path: Path, principal: object, token: str) -> dict[str, object]:
    identity = Principal.model_validate(principal)
    if not isinstance(token, str) or not 8 <= len(token) <= 128:
        raise ValueError("principal token is out of bounds")
    token_sha256 = digest(token)
    scopes = canonical(identity.scopes)
    with ledger(path) as db:
        ensure_schema(db)
        existing = db.execute(
            "SELECT * FROM synthetic_principals WHERE principal_id=?", (identity.principal_id,)
        ).fetchone()
        if existing:
            if (
                existing["worker_id"] != identity.worker_id
                or existing["scopes"] != scopes
                or existing["token_sha256"] != token_sha256
            ):
                raise ValueError("principal is already registered with a different binding")
            return public_principal(existing)
        db.execute(
            "INSERT INTO synthetic_principals VALUES(?,?,?,?)",
            (identity.principal_id, identity.worker_id, scopes, token_sha256),
        )
        return public_principal(
            db.execute("SELECT * FROM synthetic_principals WHERE principal_id=?", (identity.principal_id,)).fetchone()
        )


def intake_ticket(path: Path, ticket: object, evidence: object) -> dict[str, object]:
    parsed = Ticket.model_validate(ticket)
    try:
        packet = Packet.model_validate(evidence)
    except ValidationError as exc:
        raise ValueError("packet evidence failed validation") from exc
    packet_json = canonical(packet.model_dump(by_alias=True))
    if len(packet_json.encode()) > MAX_PACKET_BYTES:
        raise ValueError("packet exceeds 64 KiB")
    if digest(packet_json) != parsed.reviewed_context_revision:
        raise ValueError("ticket context revision does not match the reviewed packet")
    ticket_json = canonical(parsed.model_dump(by_alias=True))
    with ledger(path) as db:
        ensure_schema(db)
        existing = db.execute(
            "SELECT * FROM synthetic_tickets WHERE correlation_id=? OR ticket_ref=?",
            (parsed.correlation_id, parsed.ticket_ref),
        ).fetchone()
        if existing:
            if existing["ticket"] != ticket_json or existing["packet"] != packet_json:
                raise ValueError("ticket correlation is already bound to different reviewed content")
            return ticket_receipt(db, existing["correlation_id"])
        db.execute(
            "INSERT INTO synthetic_tickets VALUES(?,?,?,?,?,?)",
            (parsed.correlation_id, parsed.ticket_ref, ticket_json, packet_json, 1, "incomplete"),
        )
        return ticket_receipt(db, parsed.correlation_id)


def assign_lease(path: Path, correlation_id: str, principal_id: str, token: str) -> dict[str, object]:
    with ledger(path) as db:
        ensure_schema(db)
        ticket = load_ticket(db, correlation_id)
        parsed = Ticket.model_validate_json(ticket["ticket"])
        if parsed.dependencies:
            raise ValueError("ticket dependencies are unmet")
        principal = authenticate(db, principal_id, token)
        current = active_lease(db, correlation_id)
        if current is not None:
            current = refresh_lease(db, current)
        if current is not None and current["state"] == "active":
            if current["principal_id"] != principal_id:
                raise ValueError("ticket already has an active lease for another principal")
            return public_lease(current)
        previous = db.execute(
            "SELECT MAX(generation) FROM synthetic_leases WHERE correlation_id=?", (correlation_id,)
        ).fetchone()[0]
        generation = 1 if previous is None else int(previous) + 1
        issued = now()
        expires = issued + timedelta(seconds=parsed.time_bound_seconds)
        lease_id = digest(
            canonical([POLICY, correlation_id, principal_id, generation, parsed.reviewed_context_revision])
        )
        db.execute(
            "INSERT INTO synthetic_leases VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                lease_id,
                correlation_id,
                principal_id,
                principal["worker_id"],
                parsed.ticket_ref,
                generation,
                "active",
                iso(issued),
                iso(expires),
                0,
            ),
        )
        return public_lease(lease_row(db, lease_id))


def require_live_lease(
    db: sqlite3.Connection, lease_id: str, principal_id: str, token: str, generation: int
) -> tuple[sqlite3.Row, sqlite3.Row, Ticket]:
    authenticate(db, principal_id, token)
    lease = refresh_lease(db, lease_row(db, lease_id))
    if lease["principal_id"] != principal_id:
        raise ValueError("lease is bound to another principal")
    if lease["generation"] != generation:
        raise ValueError("stale worker generation")
    if lease["state"] == "revoked":
        raise ValueError("lease is revoked")
    if lease["state"] == "expired":
        raise ValueError("lease is expired")
    if lease["state"] != "active":
        raise ValueError("lease is not active")
    ticket = load_ticket(db, lease["correlation_id"])
    return lease, ticket, Ticket.model_validate_json(ticket["ticket"])


def deny_receipt(lease: sqlite3.Row | dict[str, object], reason: str) -> dict[str, object]:
    return {
        "schema": "sage.synthetic-decision.v1",
        "policy": POLICY,
        "label": SYNTHETIC_LABEL,
        "lease_id": lease["lease_id"],
        "decision": Decision.DENY.value,
        "state": "denied",
        "reason": reason,
    }


def submit_leased(
    path: Path,
    lease_id: str,
    principal_id: str,
    token: str,
    generation: int,
    proposal: bytes,
) -> dict[str, object]:
    if len(proposal) > MAX_SUBMISSION_BYTES:
        raise ValueError("action exceeds 4 KiB")
    with ledger(path) as db:
        ensure_schema(db)
        lease, ticket, parsed = require_live_lease(db, lease_id, principal_id, token, generation)
        principal = authenticate(db, principal_id, token)
        if lease["submissions"] >= parsed.budget_bound:
            return deny_receipt(lease, "budget-exhausted")
        try:
            action = json.loads(proposal.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("action is not valid JSON") from exc
        operation = action.get("operation") if isinstance(action, dict) else None
        scopes = set(json.loads(principal["scopes"])) & set(parsed.allowed_scopes)
        packet = json.loads(ticket["packet"])
        worker_id = lease["worker_id"]
        task_id = lease["task_id"]
        lease_view = dict(lease)
        db.execute("UPDATE synthetic_leases SET submissions=submissions+1 WHERE lease_id=?", (lease_id,))
    if operation in {"preview", "save-brief"} and operation not in scopes:
        return deny_receipt(lease_view, "scope-denied")
    receipt = submit(path, packet, worker_id, task_id, proposal)
    with ledger(path) as db:
        ensure_schema(db)
        db.execute(
            "INSERT INTO synthetic_submissions(lease_id, action_id, operation) VALUES(?,?,?)",
            (lease_id, receipt["action_id"], receipt["intent"]["action"]["operation"]),
        )
    return receipt


def action_lease(db: sqlite3.Connection, action_id: str) -> sqlite3.Row:
    row = db.execute(
        """SELECT synthetic_leases.* FROM synthetic_submissions
           JOIN synthetic_leases ON synthetic_leases.lease_id = synthetic_submissions.lease_id
           WHERE synthetic_submissions.action_id=? ORDER BY synthetic_submissions.seq DESC""",
        (action_id,),
    ).fetchone()
    if row is None:
        raise ValueError("action is not bound to a synthetic lease")
    return refresh_lease(db, row)


def approve_leased(path: Path, action_id: str) -> dict[str, object]:
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        ensure_schema(db)
        lease = action_lease(db, action_id)
        if lease["state"] == "revoked":
            raise ValueError("lease is revoked")
        if lease["state"] == "expired":
            raise ValueError("lease is expired")
        if lease["state"] != "active":
            raise ValueError("lease is not active")
    return approve_action(path, action_id)


def revoke_lease(path: Path, lease_id: str) -> dict[str, object]:
    with ledger(path) as db:
        ensure_schema(db)
        lease = refresh_lease(db, lease_row(db, lease_id))
        if lease["state"] == "active":
            db.execute("UPDATE synthetic_leases SET state='revoked' WHERE lease_id=?", (lease_id,))
        return public_lease(lease_row(db, lease_id))


def completion_action(db: sqlite3.Connection, lease_id: str) -> str | None:
    row = db.execute(
        """SELECT action_id FROM synthetic_submissions
           WHERE lease_id=? AND operation='save-brief' ORDER BY seq DESC""",
        (lease_id,),
    ).fetchone()
    return None if row is None else row["action_id"]


def store_completion(db: sqlite3.Connection, correlation_id: str, receipt: dict[str, object]) -> dict[str, object]:
    packed = canonical(receipt)
    db.execute(
        """INSERT INTO synthetic_completions VALUES(?,?,?)
           ON CONFLICT(correlation_id) DO UPDATE SET
           receipt=excluded.receipt, receipt_sha256=excluded.receipt_sha256""",
        (correlation_id, packed, digest(canonical([POLICY, correlation_id, packed]))),
    )
    status = "complete" if receipt["status"] == "accepted" else "incomplete"
    db.execute("UPDATE synthetic_tickets SET status=? WHERE correlation_id=?", (status, correlation_id))
    return receipt


def rejected(
    lease: sqlite3.Row,
    *,
    claim: str,
    reason: str,
    action_id: str | None = None,
    observation: dict[str, object] | None = None,
) -> dict[str, object]:
    receipt: dict[str, object] = {
        "schema": "sage.synthetic-completion.v1",
        "policy": POLICY,
        "label": SYNTHETIC_LABEL,
        "correlation_id": lease["correlation_id"],
        "lease_id": lease["lease_id"],
        "principal_id": lease["principal_id"],
        "claim": claim,
        "accepted": False,
        "status": "rejected",
        "reason": reason,
    }
    if action_id is not None:
        receipt["action_id"] = action_id
    if observation is not None:
        receipt["observation"] = observation
    return receipt


def record_completion(
    path: Path,
    lease_id: str,
    principal_id: str,
    token: str,
    envelope: bytes | None,
    session_id: str,
    call_id: str,
    claim: str = "complete",
) -> dict[str, object]:
    if envelope is not None and len(envelope) > MAX_EVIDENCE_BYTES:
        raise ValueError("Gage evidence exceeds 4 KiB")
    with ledger(path) as db:
        ensure_schema(db)
        lease = refresh_lease(db, lease_row(db, lease_id))
        authenticate(db, principal_id, token)
        if lease["principal_id"] != principal_id:
            raise ValueError("lease is bound to another principal")
        action_id = completion_action(db, lease_id)
        if action_id is None:
            receipt = rejected(lease, claim=claim, reason="missing-receipt")
            return store_completion(db, lease["correlation_id"], receipt)
        governed = governed_receipt(db, action_id)[0]
        if governed["state"] != "verified":
            receipt = rejected(lease, claim=claim, reason="missing-receipt", action_id=action_id)
            return store_completion(db, lease["correlation_id"], receipt)
        if envelope is None:
            receipt = rejected(lease, claim=claim, reason="missing-evidence", action_id=action_id)
            return store_completion(db, lease["correlation_id"], receipt)
    evidence = record_evidence(path, action_id, session_id, call_id, envelope)
    observation = None
    records = cast(list[dict[str, object]], evidence["records"])
    if records:
        observation = cast(dict[str, object], cast(dict[str, object], records[0]["evidence"])["observation"])
        claimed = cast(dict[str, object], records[0]["evidence"])["claim"]
    else:
        claimed = claim
    with ledger(path) as db:
        ensure_schema(db)
        lease = lease_row(db, lease_id)
        if evidence["status"] == "accepted":
            receipt = {
                "schema": "sage.synthetic-completion.v1",
                "policy": POLICY,
                "label": SYNTHETIC_LABEL,
                "correlation_id": lease["correlation_id"],
                "lease_id": lease["lease_id"],
                "principal_id": lease["principal_id"],
                "action_id": action_id,
                "claim": claimed,
                "accepted": True,
                "status": "accepted",
                "reason": "evidence-bound-receipt",
                "governed_receipt_sha256": evidence["governed_receipt_sha256"],
                "observation": observation,
            }
        else:
            receipt = rejected(
                lease,
                claim=str(claimed),
                reason=str(evidence["status"]),
                action_id=action_id,
                observation=observation,
            )
            receipt["governed_receipt_sha256"] = evidence["governed_receipt_sha256"]
        return store_completion(db, lease["correlation_id"], receipt)


def inspect_ticket(path: Path, correlation_id: str) -> dict[str, object]:
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        ensure_schema(db)
        return ticket_receipt(db, correlation_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect-ticket")
    inspect.add_argument("correlation_id")
    args = parser.parse_args()
    if args.command == "inspect-ticket":
        print(json.dumps(inspect_ticket(args.db, args.correlation_id), indent=2, ensure_ascii=False))
        return 0
    raise ValueError("unknown command")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
