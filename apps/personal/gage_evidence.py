"""Verify a bounded, operator-projected Gage 0.8.0 observation against a SAGE run."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import AwareDatetime, Field, StringConstraints

from .control import canonical, digest, ledger
from .governed import Contract, Sha256
from .governed import receipt as governed_receipt

POLICY = "personal.gage-evidence.v1"
MAX_EVIDENCE_BYTES = 4096
NativeId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]


class Observation(Contract):
    session_id: NativeId
    call_id: NativeId
    observed_at: AwareDatetime
    is_error: bool
    output_sha256: Sha256


class GageEvidence(Contract):
    version: Literal["sage.gage-evidence.v1"] = Field(alias="schema")
    gage_version: Literal["0.8.0"]
    gage_release_commit: Literal["e9973b3db0f64ef346df502bbe807bbd6b4e0cca"]
    gage_archive_sha256: Literal["c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0"]
    driver: Literal["codex"]
    action_id: Sha256
    governed_receipt_sha256: Sha256
    claim: Literal["complete", "incomplete"]
    observation: Observation


class EvidenceRecord(Contract):
    imported_at: AwareDatetime
    evidence: GageEvidence


class EvidenceHistory(Contract):
    records: tuple[EvidenceRecord, ...] = Field(min_length=1, max_length=2)


def binding(evidence: GageEvidence) -> tuple[str, str]:
    return evidence.observation.session_id, evidence.observation.call_id


def check_evidence(record: EvidenceRecord, governed: dict[str, object], governed_sha256: str) -> None:
    evidence = record.evidence
    if evidence.action_id != governed["action_id"]:
        raise ValueError("Gage evidence belongs to another governed action")
    if governed["state"] != "verified":
        raise ValueError("governed action is not verified")
    if evidence.governed_receipt_sha256 != governed_sha256:
        raise ValueError("stale Gage evidence: governed receipt digest differs")
    events = cast(list[dict[str, str]], governed["events"])
    verified_at = datetime.fromisoformat(events[-1]["at"])
    if verified_at.tzinfo is None:
        raise ValueError("governed verification timestamp lacks a timezone")
    observed_at = evidence.observation.observed_at
    if observed_at < verified_at:
        raise ValueError("stale Gage evidence: observation predates governed verification")
    if observed_at > record.imported_at:
        raise ValueError("Gage observation is dated after import")


def load_records(db: sqlite3.Connection, action_id: str) -> tuple[dict[str, object], str, tuple[EvidenceRecord, ...]]:
    governed, _ = governed_receipt(db, action_id)
    governed_sha256 = digest(canonical(governed))
    db.execute("""CREATE TABLE IF NOT EXISTS governed_gage_evidence (
        action_id TEXT PRIMARY KEY NOT NULL,
        session_id TEXT NOT NULL, call_id TEXT NOT NULL,
        history TEXT NOT NULL, history_sha256 TEXT NOT NULL,
        UNIQUE (session_id, call_id))""")
    row = db.execute("SELECT * FROM governed_gage_evidence WHERE action_id=?", (action_id,)).fetchone()
    if row is None:
        return governed, governed_sha256, ()
    session = (row["session_id"], row["call_id"])
    if row["history_sha256"] != digest(canonical([POLICY, action_id, session, row["history"]])):
        raise ValueError("stored Gage evidence history failed verification")
    records = EvidenceHistory.model_validate_json(row["history"]).records
    for record in records:
        check_evidence(record, governed, governed_sha256)
        if binding(record.evidence) != session:
            raise ValueError("stored Gage session or call binding differs")
    if len(records) == 2 and records[0].evidence == records[1].evidence:
        raise ValueError("stored conflicting Gage evidence failed verification")
    return governed, governed_sha256, records


def evidence_receipt(
    governed: dict[str, object], governed_sha256: str, records: tuple[EvidenceRecord, ...]
) -> dict[str, object]:
    if governed["state"] != "verified":
        status = "action-unverified"
    elif not records:
        status = "missing-evidence"
    elif len(records) == 2:
        status = "conflicting-evidence"
    else:
        evidence = records[0].evidence
        if evidence.claim != "complete":
            status = "completion-not-claimed"
        elif evidence.observation.is_error:
            status = "tool-error-conflicts-with-claim"
        elif evidence.observation.output_sha256 != governed["brief_sha256"]:
            status = "result-digest-mismatch"
        else:
            status = "accepted"
    receipt_records = []
    for record in records:
        packed = record.model_dump(mode="json", by_alias=True)
        receipt_records.append({"record_sha256": digest(canonical([POLICY, packed])), **packed})
    return {
        "schema": "sage.gage-evidence-receipt.v1",
        "policy": POLICY,
        "action_id": governed["action_id"],
        "governed_receipt_sha256": governed_sha256,
        "status": status,
        "records": receipt_records,
    }


def record_evidence(path: Path, action_id: str, session_id: str, call_id: str, proposal: bytes) -> dict[str, object]:
    if len(proposal) > MAX_EVIDENCE_BYTES:
        raise ValueError("Gage evidence exceeds 4 KiB")
    evidence = GageEvidence.model_validate_json(proposal)
    session = (session_id, call_id)
    if evidence.action_id != action_id or binding(evidence) != session:
        raise ValueError("Gage evidence differs from the operator's action, session or call binding")
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        governed, governed_sha256, records = load_records(db, action_id)
        if records and binding(records[0].evidence) != session:
            raise ValueError("governed action already has a different Gage session or call binding")
        if any(stored.evidence == evidence for stored in records):
            return evidence_receipt(governed, governed_sha256, records)
        record = EvidenceRecord(imported_at=datetime.now(UTC), evidence=evidence)
        check_evidence(record, governed, governed_sha256)
        if len(records) == 2:
            raise ValueError("governed action already has conflicting Gage evidence")
        bound = db.execute(
            "SELECT action_id FROM governed_gage_evidence WHERE session_id=? AND call_id=?", session
        ).fetchone()
        if bound and bound["action_id"] != action_id:
            raise ValueError("Gage session and call already belong to another governed action")
        records = (*records, record)
        history = canonical(EvidenceHistory(records=records).model_dump(mode="json", by_alias=True))
        history_sha256 = digest(canonical([POLICY, action_id, session, history]))
        db.execute(
            """INSERT INTO governed_gage_evidence VALUES(?,?,?,?,?)
                ON CONFLICT(action_id) DO UPDATE SET
                history=excluded.history, history_sha256=excluded.history_sha256""",
            (action_id, session_id, call_id, history, history_sha256),
        )
        return evidence_receipt(governed, governed_sha256, records)


def inspect_evidence(path: Path, action_id: str) -> dict[str, object]:
    if not path.is_file():
        raise ValueError("ledger does not exist")
    with ledger(path) as db:
        return evidence_receipt(*load_records(db, action_id))
