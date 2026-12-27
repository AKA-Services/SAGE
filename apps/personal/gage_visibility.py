"""SYNTHETIC three-session visibility over Gage-shaped observation records.

Gage remains an upstream observation tool. This module reconciles disposable
fixture projections only. It does not run Gage, read live harness histories, or
authorize or complete a SAGE action. The existing sage.gage-evidence.v1 envelope
stays Codex- and Gage-0.8.0-pinned.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field

from .control import digest
from .gage_evidence import NativeId
from .governed import Contract, Sha256

POLICY = "personal.gage-visibility.v1"
FIXTURE_PATH = Path(__file__).resolve().parents[2] / "tests/fixtures/personal/SYNTHETIC_three_session_visibility.json"
CORRELATION_KEYS = ("session_id", "tool_call_id")
IN_SCOPE_HARNESSES = ("claude-code", "grok-build", "antigravity")
IN_SCOPE = "personal-synthetic"
SUCCESS_OUTPUT = "SYNTHETIC tool output: fixture only"
SUCCESS_SHA256 = digest(SUCCESS_OUTPUT)
PINNED_GAGE_080 = {
    "gage_version": "0.8.0",
    "gage_release_commit": "e9973b3db0f64ef346df502bbe807bbd6b4e0cca",
    "gage_archive_sha256": "c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0",
}
SCHEMA_DELTA_080_TO_051 = {
    "pinned_offline_fixture": {
        "gage_version": "0.8.0",
        "gage_release_commit": PINNED_GAGE_080["gage_release_commit"],
        "gage_archive_sha256": PINNED_GAGE_080["gage_archive_sha256"],
        "record_schema": "gage-0.8.0-tool-use-projection",
        "tool_use_id_field": "id",
        "error_field": "is_error",
        "timestamp_field": "result_timestamp",
        "output_digest_field": "output_sha256",
        "sage_v1_call_field": "call_id",
        "sage_v1_driver": "codex",
        "native_sources": ["claude", "codex", "pi"],
    },
    "local_observation_records": {
        "gage_version": "0.5.1",
        "published_gageml_gage_tag": False,
        "record_schema": "gage-0.5.1-observation",
        "tool_use_id_field": "call_id",
        "error_field": "error",
        "timestamp_field": "timestamp",
        "output_digest_field": "output_digest",
        "notes": (
            "SYNTHETIC stand-in for local 0.5.1 observation records. "
            "gageml/gage publishes 0.5.0 and 0.8.0, not 0.5.1. "
            "This isolated prototype did not inspect a live host Gage install."
        ),
    },
    "mapping": {
        "session_id": "session_id",
        "tool_call_id_from_080": "id",
        "tool_call_id_from_051": "call_id",
        "sage_v1_call_id": "tool_call_id",
        "is_error_from_051": "error",
        "output_sha256_from_051": "output_digest",
        "observed_at_from_080": "result_timestamp",
        "observed_at_from_051": "timestamp",
    },
    "compatibility": "fail-closed-unless-explicitly-mapped",
    "open_live_binding_gaps": [
        "Confirm the live Gage version and whether it is the pinned 0.8.0 archive or a local 0.5.1 interface.",
        "Gage 0.8.0 native sources are claude, codex, and pi; grok-build and antigravity have no pinned driver.",
        "sage.gage-evidence.v1 still accepts driver=codex and gage_version=0.8.0 only.",
        "Live host binding needs explicit authorization; this fixture is SYNTHETIC.",
    ],
}

FailStatus = Literal[
    "visible",
    "missing-evidence",
    "unverified-provenance",
    "tool-error-conflicts-with-claim",
    "excluded-out-of-scope",
    "incompatible-schema",
    "duplicate-correlation",
    "incomplete-session-set",
]
STATUS_PRIORITY: tuple[FailStatus, ...] = (
    "excluded-out-of-scope",
    "duplicate-correlation",
    "incompatible-schema",
    "unverified-provenance",
    "missing-evidence",
    "tool-error-conflicts-with-claim",
    "incomplete-session-set",
)


class FixtureHeader(Contract):
    version: Literal["sage.synthetic-gage-visibility.v1"] = Field(alias="schema")
    label: Literal["SYNTHETIC"]
    live_host_observation: Literal[False]
    observation_source: Literal["gage-upstream-projection"]
    notes: str
    pinned_gage: dict[str, str]
    sessions: list[dict[str, object]] = Field(min_length=1)


class NormalizedObservation(Contract):
    session_id: NativeId
    tool_call_id: NativeId
    native_id_field: str
    observed_at: AwareDatetime
    is_error: bool
    output_sha256: Sha256
    mapped_from: Literal["gage-0.8.0-tool-use-projection", "gage-0.5.1-observation"]


def load_synthetic_fixture(path: Path = FIXTURE_PATH) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    header = FixtureHeader.model_validate(payload)
    if header.pinned_gage != PINNED_GAGE_080 | {"driver_in_sage_v1_envelope": "codex"}:
        raise ValueError("SYNTHETIC fixture Gage pin differs from the SAGE 0.8.0 envelope")
    return payload


def _tags(session: dict[str, object]) -> tuple[str, ...]:
    tags = session.get("tags", ())
    if not isinstance(tags, list | tuple):
        return ()
    return tuple(str(tag) for tag in tags)


def _excluded_reason(session: dict[str, object]) -> str | None:
    tags = {tag.lower() for tag in _tags(session)}
    scope = str(session.get("scope", ""))
    harness = str(session.get("harness", ""))
    if scope == "employer" or "employer" in tags:
        return "employer-tagged"
    if harness not in IN_SCOPE_HARNESSES or scope != IN_SCOPE:
        return "out-of-scope"
    if session.get("label") != "SYNTHETIC":
        return "out-of-scope"
    return None


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("incompatible-schema")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("incompatible-schema")
    return parsed


def _normalize(session: dict[str, object]) -> NormalizedObservation:
    observation = session.get("observation")
    if not isinstance(observation, dict):
        raise ValueError("missing-evidence")
    version = session.get("gage_version")
    schema = session.get("record_schema")
    session_id = str(session["session_id"])
    if observation.get("session_id") != session_id:
        raise ValueError("incompatible-schema")
    if version == "0.8.0" and schema == "gage-0.8.0-tool-use-projection":
        native_id = observation.get("id")
        tool_call_id = observation.get("tool_call_id", native_id)
        if native_id != tool_call_id or observation.get("native_id_field") != "id":
            raise ValueError("incompatible-schema")
        is_error = observation["is_error"]
        if not isinstance(is_error, bool):
            raise ValueError("incompatible-schema")
        return NormalizedObservation(
            session_id=session_id,
            tool_call_id=str(tool_call_id),
            native_id_field="id",
            observed_at=_timestamp(observation["result_timestamp"]),
            is_error=is_error,
            output_sha256=str(observation["output_sha256"]),
            mapped_from="gage-0.8.0-tool-use-projection",
        )
    if version == "0.5.1" and schema == "gage-0.5.1-observation":
        is_error = observation["error"]
        if not isinstance(is_error, bool):
            raise ValueError("incompatible-schema")
        return NormalizedObservation(
            session_id=session_id,
            tool_call_id=str(observation["call_id"]),
            native_id_field="call_id",
            observed_at=_timestamp(observation["timestamp"]),
            is_error=is_error,
            output_sha256=str(observation["output_digest"]),
            mapped_from="gage-0.5.1-observation",
        )
    raise ValueError("incompatible-schema")


def reconcile_visibility(payload: dict[str, object]) -> dict[str, object]:
    if payload.get("label") != "SYNTHETIC" or payload.get("live_host_observation") is not False:
        raise ValueError("visibility fixture must be labeled SYNTHETIC and must not claim live host observation")
    sessions = payload.get("sessions")
    if not isinstance(sessions, list):
        raise ValueError("SYNTHETIC visibility fixture requires a session list")

    visible: list[dict[str, object]] = []
    missing: list[dict[str, object]] = []
    rejected: list[dict[str, object]] = []
    excluded: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []
    seen: dict[tuple[str, str], str] = {}
    failures: set[FailStatus] = set()
    mapped_051 = 0
    accepted_080 = 0
    incompatible = 0

    for raw in sessions:
        if not isinstance(raw, dict):
            raise ValueError("SYNTHETIC session record must be an object")
        harness = str(raw.get("harness", ""))
        session_id = str(raw.get("session_id", ""))
        reason = _excluded_reason(raw)
        if reason is not None:
            excluded.append({"harness": harness, "session_id": session_id, "reason": reason, "label": "SYNTHETIC"})
            failures.add("excluded-out-of-scope")
            continue
        if raw.get("provenance") != "verified":
            rejected.append(
                {"harness": harness, "session_id": session_id, "reason": "unverified-provenance", "label": "SYNTHETIC"}
            )
            failures.add("unverified-provenance")
            continue
        if raw.get("observation") is None:
            missing.append(
                {"harness": harness, "session_id": session_id, "reason": "missing-evidence", "label": "SYNTHETIC"}
            )
            failures.add("missing-evidence")
            continue
        try:
            observation = _normalize(raw)
        except (KeyError, TypeError, ValueError):
            rejected.append(
                {"harness": harness, "session_id": session_id, "reason": "incompatible-schema", "label": "SYNTHETIC"}
            )
            failures.add("incompatible-schema")
            incompatible += 1
            continue
        key = (observation.session_id, observation.tool_call_id)
        if key in seen or any(item["session_id"] == session_id for item in visible):
            duplicates.append(
                {
                    "harness": harness,
                    "session_id": observation.session_id,
                    "tool_call_id": observation.tool_call_id,
                    "reason": "duplicate-correlation",
                    "label": "SYNTHETIC",
                }
            )
            failures.add("duplicate-correlation")
            continue
        seen[key] = harness
        if raw.get("claim") == "complete" and observation.is_error:
            rejected.append(
                {
                    "harness": harness,
                    "session_id": session_id,
                    "reason": "tool-error-conflicts-with-claim",
                    "label": "SYNTHETIC",
                }
            )
            failures.add("tool-error-conflicts-with-claim")
            continue
        if observation.mapped_from == "gage-0.5.1-observation":
            mapped_051 += 1
        else:
            accepted_080 += 1
        visible.append(
            {
                "label": "SYNTHETIC",
                "harness": harness,
                "session_id": observation.session_id,
                "tool_call_id": observation.tool_call_id,
                "native_tool_id_field": observation.native_id_field,
                "mapped_from": observation.mapped_from,
                "observed_at": observation.observed_at.isoformat().replace("+00:00", "Z"),
                "is_error": observation.is_error,
                "output_sha256": observation.output_sha256,
                "claim": raw.get("claim"),
                "status": "correlated",
            }
        )

    visible.sort(key=lambda item: IN_SCOPE_HARNESSES.index(str(item["harness"])))
    observed_harnesses = tuple(item["harness"] for item in visible)
    if observed_harnesses != IN_SCOPE_HARNESSES and not failures:
        failures.add("incomplete-session-set")
    status: FailStatus = "visible"
    for candidate in STATUS_PRIORITY:
        if candidate in failures:
            status = candidate
            break
    return {
        "schema": "sage.gage-visibility-receipt.v1",
        "policy": POLICY,
        "label": "SYNTHETIC",
        "live_host_observation": False,
        "status": status,
        "correlation_keys": list(CORRELATION_KEYS),
        "sessions": visible if status != "incompatible-schema" else [],
        "inventory": {
            "unique_correlation_keys": len(seen),
            "duplicates": duplicates,
            "missing": missing,
            "excluded": excluded,
            "rejected": rejected,
        },
        "compatibility": {
            "pinned_records_accepted": accepted_080,
            "local_051_records_mapped": mapped_051,
            "incompatible_records_rejected": incompatible,
        },
        "schema_delta": SCHEMA_DELTA_080_TO_051,
    }
