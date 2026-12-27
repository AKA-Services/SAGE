"""SYNTHETIC three-session cross-harness visibility tests.

These tests use disposable fixture records only. They do not observe a live
host, employer history, or a running Gage process.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from apps.personal.control import digest
from apps.personal.gage_evidence import GageEvidence
from apps.personal.gage_visibility import (
    CORRELATION_KEYS,
    FIXTURE_PATH,
    PINNED_GAGE_080,
    SCHEMA_DELTA_080_TO_051,
    load_synthetic_fixture,
    reconcile_visibility,
)
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
HARNESSES = ("claude-code", "grok-build", "antigravity")
SUCCESS_SHA256 = digest("SYNTHETIC tool output: fixture only")
FAILURE_SHA256 = digest("SYNTHETIC tool output: synthetic check failed; fixture only")


def fixture() -> dict[str, object]:
    return load_synthetic_fixture()


def sessions(data: dict[str, object] | None = None) -> list[dict[str, object]]:
    payload = data if data is not None else fixture()
    records = payload["sessions"]
    assert isinstance(records, list)
    return records


def session_for(harness: str, data: dict[str, object] | None = None) -> dict[str, object]:
    for record in sessions(data):
        if record["harness"] == harness:
            return record
    raise AssertionError(f"missing SYNTHETIC session for {harness}")


def test_synthetic_fixture_is_labeled_and_reproducible() -> None:
    first = load_synthetic_fixture()
    second = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert first == second
    assert first["label"] == "SYNTHETIC"
    assert first["live_host_observation"] is False
    assert first["schema"] == "sage.synthetic-gage-visibility.v1"
    assert "SYNTHETIC" in FIXTURE_PATH.name
    assert {record["harness"] for record in sessions(first)} == set(HARNESSES)
    assert all(record["label"] == "SYNTHETIC" for record in sessions(first))
    assert all(record["scope"] == "personal-synthetic" for record in sessions(first))


def test_three_non_codex_sessions_correlate_on_session_and_tool_call_id() -> None:
    receipt = reconcile_visibility(fixture())
    assert receipt["label"] == "SYNTHETIC"
    assert receipt["live_host_observation"] is False
    assert receipt["status"] == "visible"
    assert receipt["correlation_keys"] == list(CORRELATION_KEYS)
    assert receipt["correlation_keys"] == ["session_id", "tool_call_id"]
    observed = receipt["sessions"]
    assert [item["harness"] for item in observed] == list(HARNESSES)
    keys = {(item["session_id"], item["tool_call_id"]) for item in observed}
    assert len(keys) == 3
    for item in observed:
        source = session_for(item["harness"])
        assert item["session_id"] == source["session_id"]
        assert item["tool_call_id"] == source["observation"]["tool_call_id"]
        assert item["native_tool_id_field"] == source["observation"]["native_id_field"]
        assert item["status"] == "correlated"
    replay = reconcile_visibility(load_synthetic_fixture())
    assert replay == receipt


def test_schema_delta_between_pinned_080_and_local_051_is_explicit() -> None:
    receipt = reconcile_visibility(fixture())
    delta = receipt["schema_delta"]
    assert delta == SCHEMA_DELTA_080_TO_051
    assert delta["pinned_offline_fixture"]["gage_version"] == "0.8.0"
    assert delta["pinned_offline_fixture"]["gage_release_commit"] == PINNED_GAGE_080["gage_release_commit"]
    assert delta["pinned_offline_fixture"]["tool_use_id_field"] == "id"
    assert delta["local_observation_records"]["gage_version"] == "0.5.1"
    assert delta["local_observation_records"]["published_gageml_gage_tag"] is False
    assert delta["compatibility"] == "fail-closed-unless-explicitly-mapped"
    mapped = receipt["compatibility"]
    assert mapped["pinned_records_accepted"] == 3
    assert mapped["local_051_records_mapped"] == 0
    assert mapped["incompatible_records_rejected"] == 0


def test_local_051_observation_maps_only_through_documented_fields() -> None:
    data = fixture()
    record = session_for("claude-code", data)
    record["gage_version"] = "0.5.1"
    record["record_schema"] = "gage-0.5.1-observation"
    record["observation"] = {
        "session_id": record["session_id"],
        "call_id": "synthetic-tool-call-claude-1",
        "timestamp": "2026-12-16T12:00:00Z",
        "error": False,
        "output_digest": SUCCESS_SHA256,
        "native_id_field": "call_id",
    }
    receipt = reconcile_visibility(data)
    claude = next(item for item in receipt["sessions"] if item["harness"] == "claude-code")
    assert receipt["status"] == "visible"
    assert claude["tool_call_id"] == "synthetic-tool-call-claude-1"
    assert claude["mapped_from"] == "gage-0.5.1-observation"
    assert receipt["compatibility"]["local_051_records_mapped"] == 1


def test_unmapped_051_record_presented_as_080_fails_closed() -> None:
    data = fixture()
    record = session_for("grok-build", data)
    record["gage_version"] = "0.5.1"
    record["record_schema"] = "gage-0.8.0-tool-use-projection"
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "incompatible-schema"
    assert receipt["sessions"] == []
    grok = next(item for item in receipt["inventory"]["rejected"] if item["harness"] == "grok-build")
    assert grok["reason"] == "incompatible-schema"


def test_missing_evidence_on_any_session_fails_closed() -> None:
    data = fixture()
    session_for("antigravity", data)["observation"] = None
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "missing-evidence"
    missing = next(item for item in receipt["inventory"]["missing"] if item["harness"] == "antigravity")
    assert missing["session_id"] == session_for("antigravity")["session_id"]
    assert all(item["status"] != "correlated" or item["harness"] != "antigravity" for item in receipt["sessions"])


def test_unverified_provenance_fails_closed() -> None:
    data = fixture()
    session_for("claude-code", data)["provenance"] = "unverified"
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "unverified-provenance"
    rejected = next(item for item in receipt["inventory"]["rejected"] if item["harness"] == "claude-code")
    assert rejected["reason"] == "unverified-provenance"


def test_failed_tool_call_contradicting_claimed_success_fails_closed() -> None:
    data = fixture()
    record = session_for("grok-build", data)
    record["claim"] = "complete"
    observation = record["observation"]
    assert isinstance(observation, dict)
    observation["is_error"] = True
    observation["output_sha256"] = FAILURE_SHA256
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "tool-error-conflicts-with-claim"
    rejected = next(item for item in receipt["inventory"]["rejected"] if item["harness"] == "grok-build")
    assert rejected["reason"] == "tool-error-conflicts-with-claim"


def test_employer_tagged_session_is_excluded() -> None:
    data = fixture()
    employer = copy.deepcopy(session_for("claude-code", data))
    employer["session_id"] = "synthetic-employer-session-900"
    employer["harness"] = "claude-code"
    employer["scope"] = "employer"
    employer["tags"] = ["SYNTHETIC", "employer"]
    employer["label"] = "SYNTHETIC"
    observation = employer["observation"]
    assert isinstance(observation, dict)
    observation["session_id"] = employer["session_id"]
    observation["tool_call_id"] = "synthetic-employer-call-900"
    observation["id"] = "synthetic-employer-call-900"
    sessions(data).append(employer)
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "excluded-out-of-scope"
    excluded = receipt["inventory"]["excluded"]
    assert any(item["session_id"] == "synthetic-employer-session-900" for item in excluded)
    assert all(item["session_id"] != "synthetic-employer-session-900" for item in receipt["sessions"])
    assert "employer" in excluded[0]["reason"]


def test_out_of_scope_and_codex_records_are_rejected_from_this_set() -> None:
    data = fixture()
    outsider = copy.deepcopy(session_for("antigravity", data))
    outsider["session_id"] = "synthetic-codex-session-800"
    outsider["harness"] = "codex"
    outsider["scope"] = "personal-synthetic"
    observation = outsider["observation"]
    assert isinstance(observation, dict)
    observation["session_id"] = outsider["session_id"]
    observation["id"] = "synthetic-codex-call-800"
    observation["tool_call_id"] = "synthetic-codex-call-800"
    sessions(data).append(outsider)
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "excluded-out-of-scope"
    assert any(item["harness"] == "codex" for item in receipt["inventory"]["excluded"])
    assert all(item["harness"] != "codex" for item in receipt["sessions"])


def test_duplicate_session_or_tool_call_ids_fail_closed() -> None:
    data = fixture()
    duplicate = copy.deepcopy(session_for("claude-code", data))
    sessions(data).append(duplicate)
    receipt = reconcile_visibility(data)
    assert receipt["status"] == "duplicate-correlation"
    assert receipt["inventory"]["duplicates"]


def test_existing_v1_envelope_still_rejects_non_codex_and_051() -> None:
    envelope = {
        "schema": "sage.gage-evidence.v1",
        "gage_version": "0.8.0",
        "gage_release_commit": PINNED_GAGE_080["gage_release_commit"],
        "gage_archive_sha256": PINNED_GAGE_080["gage_archive_sha256"],
        "driver": "claude-code",
        "action_id": "0" * 64,
        "governed_receipt_sha256": "1" * 64,
        "claim": "complete",
        "observation": {
            "session_id": "synthetic-claude-session-001",
            "call_id": "synthetic-tool-call-claude-1",
            "observed_at": "2026-12-16T12:00:00Z",
            "is_error": False,
            "output_sha256": SUCCESS_SHA256,
        },
    }
    with pytest.raises(ValidationError, match="driver"):
        GageEvidence.model_validate(envelope)
    envelope["driver"] = "codex"
    envelope["gage_version"] = "0.5.1"
    with pytest.raises(ValidationError, match="gage_version"):
        GageEvidence.model_validate(envelope)


def test_visibility_receipt_omits_transcripts_and_raw_output() -> None:
    receipt = reconcile_visibility(fixture())
    packed = json.dumps(receipt)
    assert "transcript" not in packed
    assert "input_raw" not in packed
    assert "result_raw" not in packed
    assert SUCCESS_SHA256 in packed
    assert FIXTURE_PATH.is_relative_to(ROOT)
