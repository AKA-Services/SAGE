"""Submission-only contract for two local actions in the personal alpha."""

import sqlite3
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .control import Identifier, Packet, canonical, digest, event, ledger, render

POLICY = "personal.governed.v1"
MAX_SUBMISSION_BYTES = 4096
MAX_PACKET_BYTES = 65536
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Capability = Literal["read-sources", "store-brief"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class Resource(Contract):
    kind: Literal["reviewed-packet", "ledger-brief"]
    packet_sha256: Sha256


class Action(Contract):
    version: Literal["sage.action.v1"] = Field(alias="schema")
    operation: Identifier
    capability: Capability
    resource: Resource


class WorkerIdentity(Contract):
    worker_id: Identifier


class TaskContext(Contract):
    task_id: Identifier
    packet_sha256: Sha256


class Intent(Contract):
    identity: WorkerIdentity
    context: TaskContext
    action: Action


class Decision(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


def decide(intent: Intent) -> Decision:
    action = intent.action
    if action.resource.packet_sha256 != intent.context.packet_sha256:
        return Decision.DENY
    return {
        ("preview", "read-sources", "reviewed-packet"): Decision.ALLOW,
        ("save-brief", "store-brief", "ledger-brief"): Decision.ASK,
    }.get((action.operation, action.capability, action.resource.kind), Decision.DENY)


def action_id_for(intent_json: str) -> str:
    return digest(canonical([POLICY, intent_json]))


def receipt(db: sqlite3.Connection, action_id: str) -> tuple[dict[str, object], Packet]:
    row = db.execute("SELECT * FROM governed_runs WHERE id=?", (action_id,)).fetchone()
    if row is None:
        raise ValueError("unknown action")
    intent = Intent.model_validate_json(row["intent"])
    if action_id_for(row["intent"]) != action_id:
        raise ValueError("stored action digest mismatch")
    packet = Packet.model_validate_json(row["packet"])
    if digest(row["packet"]) != intent.context.packet_sha256:
        raise ValueError("stored evidence digest mismatch")
    decision = decide(intent)
    state = row["state"]
    history = db.execute("SELECT event, at FROM events WHERE run=? ORDER BY seq", (action_id,))
    events = [dict(entry) for entry in history]
    expected_history = {
        (Decision.ALLOW, "verified"): ["allow", "verified"],
        (Decision.ASK, "awaiting-approval"): ["ask"],
        (Decision.ASK, "verified"): ["ask", "approved", "verified"],
        (Decision.DENY, "denied"): ["deny"],
    }.get((decision, state))
    if [entry["event"] for entry in events] != expected_history:
        raise ValueError("stored history conflicts with policy")
    operation = intent.action.operation
    brief = render(packet, operation) if state == "verified" else None
    if row["brief"] != brief:
        raise ValueError("stored brief failed verification")
    result = {
        "schema": "sage.governed-receipt.v1",
        "policy": POLICY,
        "action_id": action_id,
        "intent": intent.model_dump(by_alias=True),
        "decision": decision.value,
        "state": state,
        "events": events,
    }
    if brief is not None:
        result.update(brief=brief, brief_sha256=digest(brief))
    if state == "awaiting-approval":
        result["proposed_brief"] = render(packet, operation)
    return result, packet


def finish(db: sqlite3.Connection, action_id: str, packet: Packet, operation: str) -> None:
    db.execute("UPDATE governed_runs SET state='verified', brief=? WHERE id=?", (render(packet, operation), action_id))
    event(db, action_id, "verified")


def submit(path: Path, evidence: object, worker_id: str, task_id: str, proposal: bytes) -> dict[str, object]:
    if len(proposal) > MAX_SUBMISSION_BYTES:
        raise ValueError("action exceeds 4 KiB")
    try:
        packet = Packet.model_validate(evidence)
    except ValidationError as exc:
        raise ValueError("packet evidence failed validation") from exc
    packet_json = canonical(packet.model_dump(by_alias=True))
    if len(packet_json.encode()) > MAX_PACKET_BYTES:
        raise ValueError("packet exceeds 64 KiB")
    intent = Intent(
        identity=WorkerIdentity(worker_id=worker_id),
        context=TaskContext(task_id=task_id, packet_sha256=digest(packet_json)),
        action=Action.model_validate_json(proposal),
    )
    intent_json = canonical(intent.model_dump(by_alias=True))
    action_id = action_id_for(intent_json)
    with ledger(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS governed_runs (
            id TEXT PRIMARY KEY, intent TEXT NOT NULL, packet TEXT NOT NULL,
            state TEXT NOT NULL, brief TEXT)""")
        if not db.execute("SELECT 1 FROM governed_runs WHERE id=?", (action_id,)).fetchone():
            decision = decide(intent)
            state = {Decision.ALLOW: "ready", Decision.ASK: "awaiting-approval", Decision.DENY: "denied"}[decision]
            db.execute("INSERT INTO governed_runs VALUES(?,?,?,?,NULL)", (action_id, intent_json, packet_json, state))
            event(db, action_id, decision.value)
            if decision == Decision.ALLOW:
                finish(db, action_id, packet, intent.action.operation)
        return receipt(db, action_id)[0]


def approve_action(path: Path, action_id: str) -> dict[str, object]:
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        current, packet = receipt(db, action_id)
        if current["decision"] != Decision.ASK.value:
            raise ValueError("only an Ask action can be approved")
        if current["state"] == "awaiting-approval":
            event(db, action_id, "approved")
            finish(db, action_id, packet, "save-brief")
        return receipt(db, action_id)[0]


def inspect_action(path: Path, action_id: str) -> dict[str, object]:
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        return receipt(db, action_id)[0]
