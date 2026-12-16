"""Run the local personal SAGE control plane from the repository root."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .control import approve, inspect, propose
from .gage_evidence import MAX_EVIDENCE_BYTES, inspect_evidence, record_evidence
from .governed import MAX_PACKET_BYTES, MAX_SUBMISSION_BYTES, approve_action, inspect_action, submit


def read_packet(path: Path) -> dict[str, object]:
    with path.open("rb") as stream:
        raw = stream.read(MAX_PACKET_BYTES + 1)
    if len(raw) > MAX_PACKET_BYTES:
        raise ValueError("packet exceeds 64 KiB")
    packet = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(packet, dict):
        raise ValueError("expected a packet object")
    return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(".local/sage.sqlite3"))
    sub = parser.add_subparsers(dest="command", required=True)
    proposal = sub.add_parser("propose")
    proposal.add_argument("packet", type=Path)
    proposal.add_argument("operation")
    for name in ("approve", "inspect"):
        sub.add_parser(name).add_argument("run_id")
    submission = sub.add_parser("submit", help="submit one governed action from stdin")
    submission.add_argument("packet", type=Path)
    submission.add_argument("--worker", required=True)
    submission.add_argument("--task", required=True)
    for name in ("approve-action", "inspect-action", "inspect-evidence"):
        sub.add_parser(name).add_argument("action_id")
    evidence = sub.add_parser("record-evidence", help="record one operator-reviewed Gage envelope")
    evidence.add_argument("action_id")
    evidence.add_argument("envelope", type=Path)
    evidence.add_argument("--session", required=True)
    evidence.add_argument("--call", required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out and args.out.resolve() == args.db.resolve():
        raise ValueError("receipt path must differ from the ledger")
    result: dict[str, object]
    if args.command == "propose":
        result = propose(args.db, read_packet(args.packet), args.operation)
    elif args.command == "approve":
        result = approve(args.db, args.run_id)
    elif args.command == "submit":
        result = submit(
            args.db, read_packet(args.packet), args.worker, args.task, sys.stdin.buffer.read(MAX_SUBMISSION_BYTES + 1)
        )
    elif args.command == "approve-action":
        result = approve_action(args.db, args.action_id)
    elif args.command == "inspect-action":
        result = inspect_action(args.db, args.action_id)
    elif args.command == "record-evidence":
        with args.envelope.open("rb") as stream:
            result = record_evidence(
                args.db, args.action_id, args.session, args.call, stream.read(MAX_EVIDENCE_BYTES + 1)
            )
    elif args.command == "inspect-evidence":
        result = inspect_evidence(args.db, args.action_id)
    else:
        result = inspect(args.db, args.run_id)
    output = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding="utf-8")
    else:
        print(output)
    if args.command in ("record-evidence", "inspect-evidence") and result["status"] != "accepted":
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
