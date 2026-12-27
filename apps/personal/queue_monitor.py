"""Read-only engineering run registry and queue-monitor contract prototype.

Scope: AK-12 / SAGE issue #11, "first wave" — inspect authorized status and
propose a monitoring flow only. SAGE v1.0 Sections 8-9 (explicit non-scope,
test and acceptance-gate doctrine) bound this module: it is a manual-check
evaluator, not a scheduler.

This module holds no network connection, database, or process handle. It
starts no worker, approves nothing, and sends no message. Every public
function here is a pure, read-only transform from an already-observed status
snapshot to a classification: nothing defined in this file can launch a
duplicate worker, interrupt an active one, or re-invoke itself on a timer. A
single eventual polling/event schedule remains a separate, later decision
gated on its own approval (acceptance criterion 4) and is explicitly out of
scope here.

Fail-closed rule: an ``idle`` report that lacks durable, fresh evidence is
reclassified as ``unknown`` — never trusted as a quiet success. A chat-summary
completion claim never counts as durable evidence, by construction.
"""

import hashlib
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

NativeId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]
Token = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
Reference = Annotated[str, Field(min_length=1, max_length=2048)]
NonNegativeCount = Annotated[int, Field(ge=0)]
BudgetValue = NonNegativeCount | Literal["unknown"]

DEFAULT_STALE_AFTER = timedelta(hours=1)

# RunEvaluation.reason and Alert.reason are both bounded to this length. last_evidence_ref
# is bounded to 2048 chars (Reference), so a reported-blocked reason built from it must be
# bounded deterministically rather than left to overflow those fields at classification time.
MAX_REASON_LENGTH = 512
_TRUNCATION_DIGEST_LENGTH = 16


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class RunState(StrEnum):
    """The only four statuses this registry ever reports for a run or session."""

    IDLE = "idle"
    ACTIVE = "active"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


class EvidenceKind(StrEnum):
    """What kind of durable artifact backs ``last_evidence_ref``.

    ``CHAT_SUMMARY`` is listed so a caller can report honestly that the only
    thing on hand is a chat-summary claim. It is never treated as durable
    evidence by the evaluator below.
    """

    COMMIT = "commit"
    PULL_REQUEST = "pull_request"
    TEST_REPORT = "test_report"
    LOG_EXCERPT = "log_excerpt"
    ARTIFACT_FILE = "artifact_file"
    CHAT_SUMMARY = "chat_summary"


NON_DURABLE_EVIDENCE_KINDS = frozenset({EvidenceKind.CHAT_SUMMARY})


class RunSnapshot(Contract):
    """One read-only observation of a run/session, as reported by an authorized status tool.

    Every field here is either an observed value or the explicit string
    ``"unknown"``; nothing is fabricated or defaulted. ``state`` is the
    status as reported by the harness at the moment of the check — the
    evaluator below, not this contract, applies the fail-closed override.
    """

    version: Literal["sage.queue-monitor.run-snapshot.v1"] = Field(alias="schema")
    run_id: NativeId
    session_id: NativeId
    harness: Token
    model: NativeId
    provider: Token
    worktree: Reference
    state: RunState
    last_evidence_kind: EvidenceKind | None = None
    last_evidence_ref: Reference | None = None
    last_evidence_at: AwareDatetime | None = None
    execution_limit: BudgetValue
    tokens_used: BudgetValue
    budget_remaining: BudgetValue

    @model_validator(mode="after")
    def check_evidence_triple(self) -> "RunSnapshot":
        fields = (self.last_evidence_kind, self.last_evidence_ref, self.last_evidence_at)
        if len({field is None for field in fields}) != 1:
            raise ValueError("last_evidence_kind, last_evidence_ref and last_evidence_at must all be set or all absent")
        return self


class StatusCheck(Contract):
    """One manual, human-triggered status check: a read-only batch of snapshots at one instant."""

    version: Literal["sage.queue-monitor.status-check.v1"] = Field(alias="schema")
    checked_at: AwareDatetime
    snapshots: tuple[RunSnapshot, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_unique_runs(self) -> "StatusCheck":
        keys = [(snapshot.run_id, snapshot.session_id) for snapshot in self.snapshots]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate run_id/session_id within one status check")
        return self


class RunEvaluation(Contract):
    """The classification this registry assigns to one run at one status check."""

    run_id: NativeId
    session_id: NativeId
    harness: Token
    reported_state: RunState
    effective_state: RunState
    fail_closed: bool
    reason: str | None = Field(default=None, max_length=512)


class Alert(Contract):
    """One deduplicated, actionable exception surfaced from a status check."""

    run_id: NativeId
    session_id: NativeId
    state: RunState
    reason: str = Field(min_length=1, max_length=512)
    checked_at: AwareDatetime


ALERT_STATES = frozenset({RunState.BLOCKED, RunState.UNKNOWN})


class CheckResult(Contract):
    """The outcome of one manual status check: classifications plus any new alerts.

    ``launched_workers`` and ``interrupted_workers`` are pinned to zero by
    their type. This registry is read-only: it has no code path that could
    produce any other value.
    """

    version: Literal["sage.queue-monitor.check-result.v1"] = Field(
        default="sage.queue-monitor.check-result.v1", alias="schema"
    )
    checked_at: AwareDatetime
    evaluations: tuple[RunEvaluation, ...]
    alerts: tuple[Alert, ...]
    emit_alert: bool
    launched_workers: Literal[0] = 0
    interrupted_workers: Literal[0] = 0

    @model_validator(mode="after")
    def check_alert_consistency(self) -> "CheckResult":
        if self.emit_alert != bool(self.alerts):
            raise ValueError("emit_alert must be true if and only if this check carries a new alert")
        for alert in self.alerts:
            if alert.state not in ALERT_STATES:
                raise ValueError("an alert must report a blocked or unknown state")
        return self


def _bounded_reason(text: str, *, limit: int = MAX_REASON_LENGTH) -> str:
    """Bound ``text`` to ``limit`` characters without ever raising.

    A reason built from an observed field (such as ``last_evidence_ref``,
    bounded to 2048 chars) must still fit in the 512-char ``reason`` fields
    it is classified into. Short text passes through unchanged. Text over
    the limit is truncated with a deterministic marker carrying a content
    hash of the full original text, so two distinct long references that
    happen to share a long common prefix are never deduplicated as the same
    exception: their hashes, and so their bounded reasons, still differ.
    """
    if len(text) <= limit:
        return text
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:_TRUNCATION_DIGEST_LENGTH]
    marker = f"…[truncated sha256:{digest}]"
    prefix_length = max(limit - len(marker), 0)
    return text[:prefix_length] + marker


def _evidence_is_durable(
    snapshot: RunSnapshot, checked_at: datetime, stale_after: timedelta
) -> tuple[bool, str | None]:
    if snapshot.last_evidence_kind is None or snapshot.last_evidence_at is None:
        return False, "no evidence observed"
    if snapshot.last_evidence_kind in NON_DURABLE_EVIDENCE_KINDS:
        return False, "chat-summary-only completion claim is not evidence"
    if snapshot.last_evidence_at > checked_at:
        return False, "evidence is dated after the status check"
    if checked_at - snapshot.last_evidence_at > stale_after:
        return False, "evidence is stale"
    return True, None


def classify(
    snapshot: RunSnapshot, checked_at: datetime, *, stale_after: timedelta = DEFAULT_STALE_AFTER
) -> RunEvaluation:
    """Classify one observed snapshot at one instant. Pure; makes no call of any kind.

    An ``idle`` report without fresh, durable evidence is reclassified as
    ``unknown`` and never trusted as a quiet success. ``active`` and
    ``blocked`` are live statuses, not completion claims, and are reported as
    observed.
    """
    durable, non_durable_reason = _evidence_is_durable(snapshot, checked_at, stale_after)
    reported = snapshot.state
    common = {
        "run_id": snapshot.run_id,
        "session_id": snapshot.session_id,
        "harness": snapshot.harness,
    }
    if reported is RunState.IDLE and not durable:
        return RunEvaluation(
            **common,
            reported_state=reported,
            effective_state=RunState.UNKNOWN,
            fail_closed=True,
            reason=non_durable_reason,
        )
    if reported is RunState.BLOCKED:
        reason = (
            _bounded_reason(snapshot.last_evidence_ref)
            if snapshot.last_evidence_ref
            else "blocked with no recorded evidence"
        )
        return RunEvaluation(
            **common, reported_state=reported, effective_state=RunState.BLOCKED, fail_closed=False, reason=reason
        )
    if reported is RunState.UNKNOWN:
        reason = non_durable_reason or "harness reported unknown state"
        return RunEvaluation(
            **common, reported_state=reported, effective_state=RunState.UNKNOWN, fail_closed=False, reason=reason
        )
    return RunEvaluation(**common, reported_state=reported, effective_state=reported, fail_closed=False, reason=None)


def evaluate_checks(
    checks: tuple[StatusCheck, ...], *, stale_after: timedelta = DEFAULT_STALE_AFTER
) -> tuple[CheckResult, ...]:
    """Evaluate an ordered sequence of one or more manual status checks.

    This is the sequential manual status-check evaluator: it supports any
    number of successive checks (the acceptance gate exercises three or
    more), distinguishes idle/active/blocked/unknown at every check, and
    deduplicates actionable exceptions by (run, session, effective state,
    reason) so each distinct blocker or exception is emitted exactly once
    across the whole sequence. A check whose runs are all idle or healthy
    active carries no alert.

    Pure function: alert-dedup state lives only for the duration of this one
    call and is discarded afterward. Nothing here polls, sleeps, loops
    unbounded, or re-invokes itself — each call corresponds to one batch of
    already-completed manual checks handed in by the caller.
    """
    if not checks:
        raise ValueError("at least one status check is required")
    seen: set[tuple[str, str, RunState, str | None]] = set()
    results: list[CheckResult] = []
    for check in checks:
        evaluations = tuple(
            classify(snapshot, check.checked_at, stale_after=stale_after) for snapshot in check.snapshots
        )
        alerts: list[Alert] = []
        for evaluation in evaluations:
            if evaluation.effective_state not in ALERT_STATES:
                continue
            signature = (evaluation.run_id, evaluation.session_id, evaluation.effective_state, evaluation.reason)
            if signature in seen:
                continue
            seen.add(signature)
            reason = evaluation.reason or f"run reported {evaluation.effective_state.value}"
            alerts.append(
                Alert(
                    run_id=evaluation.run_id,
                    session_id=evaluation.session_id,
                    state=evaluation.effective_state,
                    reason=reason,
                    checked_at=check.checked_at,
                )
            )
        results.append(
            CheckResult(
                checked_at=check.checked_at,
                evaluations=evaluations,
                alerts=tuple(alerts),
                emit_alert=bool(alerts),
            )
        )
    return tuple(results)
