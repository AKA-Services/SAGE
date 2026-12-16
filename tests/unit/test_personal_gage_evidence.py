import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from apps.personal.control import canonical, digest
from apps.personal.gage_evidence import inspect_evidence, record_evidence
from apps.personal.governed import approve_action, inspect_action, submit

ROOT = Path(__file__).resolve().parents[2]
SESSION = "00000000-0000-4000-8000-000000000001"
CALL = "call-fixture-1"
FIXTURE_ERROR_SHA256 = digest("GAGE_COPILOT_FIXTURE_TOOL_EVIDENCE: synthetic check failed; fixture only")


class GageEvidenceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "operator.sqlite3"

    def action(self, *, task="fixture-task", ask=False):
        body = "Synthetic source."
        packet = {
            "schema": "seem.packet.v1",
            "project": "sage-personal",
            "profile": "fixture",
            "notes": [{"id": "goal", "source": "fixture:goal", "text": body, "sha256": digest(body)}],
        }
        action = {
            "schema": "sage.action.v1",
            "operation": "save-brief" if ask else "preview",
            "capability": "store-brief" if ask else "read-sources",
            "resource": {
                "kind": "ledger-brief" if ask else "reviewed-packet",
                "packet_sha256": digest(canonical(packet)),
            },
        }
        return submit(self.db, packet, "fixture-worker", task, json.dumps(action).encode())

    def envelope(self, governed, *, failed=False):
        return {
            "schema": "sage.gage-evidence.v1",
            "gage_version": "0.8.0",
            "gage_release_commit": "e9973b3db0f64ef346df502bbe807bbd6b4e0cca",
            "gage_archive_sha256": "c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0",
            "driver": "codex",
            "action_id": governed["action_id"],
            "governed_receipt_sha256": digest(canonical(governed)),
            "claim": "complete",
            "observation": {
                "session_id": SESSION,
                "call_id": CALL,
                "observed_at": datetime.now(UTC).isoformat(),
                "is_error": failed,
                "output_sha256": FIXTURE_ERROR_SHA256 if failed else governed.get("brief_sha256", "0" * 64),
            },
        }

    def record(self, envelope, *, action_id=None, session=SESSION, call=CALL):
        return record_evidence(
            self.db, action_id or envelope["action_id"], session, call, json.dumps(envelope).encode()
        )

    def test_evidence_is_required_for_acceptance_and_cannot_approve_action(self):
        pending = self.action(ask=True)
        action_id = pending["action_id"]
        self.assertEqual(inspect_evidence(self.db, action_id)["status"], "action-unverified")
        with self.assertRaisesRegex(ValueError, "not verified"):
            self.record(self.envelope(pending))
        self.assertEqual(inspect_action(self.db, action_id), pending)
        approved = approve_action(self.db, action_id)
        missing = inspect_evidence(self.db, action_id)
        self.assertEqual((missing["status"], missing["records"]), ("missing-evidence", []))
        result = self.record(self.envelope(approved))
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(inspect_action(self.db, action_id), approved)

    def test_wrong_run_session_or_call_and_reused_observation_are_rejected(self):
        first = self.action()
        other = self.action(task="another-task")
        data = self.envelope(first)
        with self.assertRaisesRegex(ValueError, "operator"):
            self.record(data, action_id=other["action_id"])
        with self.assertRaisesRegex(ValueError, "operator"):
            self.record(data, session="another-session")
        with self.assertRaisesRegex(ValueError, "operator"):
            self.record(data, call="another-call")
        self.assertEqual(self.record(data)["status"], "accepted")
        changed_session = self.envelope(first)
        changed_session["observation"]["session_id"] = "another-session"
        with self.assertRaisesRegex(ValueError, "different Gage session"):
            self.record(changed_session, session="another-session")
        with self.assertRaisesRegex(ValueError, "another governed action"):
            self.record(self.envelope(other))
        self.assertEqual(inspect_evidence(self.db, other["action_id"])["status"], "missing-evidence")

    def test_stale_future_and_malformed_input_leave_evidence_missing(self):
        run = self.action()
        action_id = run["action_id"]
        stale = self.envelope(run)
        stale["observation"]["observed_at"] = "2000-01-01T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "predates"):
            self.record(stale)
        with self.assertRaisesRegex(ValueError, "digest differs"):
            self.record({**self.envelope(run), "governed_receipt_sha256": "0" * 64})
        future = self.envelope(run)
        future["observation"]["observed_at"] = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(ValueError, "dated after import"):
            self.record(future)
        with self.assertRaisesRegex(ValueError, "gage_version"):
            self.record({**self.envelope(run), "gage_version": "0.9.0"})
        with self.assertRaisesRegex(ValueError, "gage_release_commit"):
            self.record({**self.envelope(run), "gage_release_commit": "0" * 40})
        with self.assertRaisesRegex(ValueError, "is_error"):
            malformed = self.envelope(run)
            malformed["observation"]["is_error"] = "false"
            self.record(malformed)
        with self.assertRaisesRegex(ValueError, "4 KiB"):
            record_evidence(self.db, action_id, SESSION, CALL, b"x" * 4097)
        self.assertEqual(inspect_evidence(self.db, action_id)["status"], "missing-evidence")

    def test_false_result_digest_never_accepts_completion(self):
        run = self.action()
        data = self.envelope(run)
        data["observation"]["output_sha256"] = "0" * 64
        self.assertEqual(self.record(data)["status"], "result-digest-mismatch")

    def test_concurrent_duplicate_and_conflict_remain_auditable(self):
        run = self.action()
        data = self.envelope(run)
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(lambda _: self.record(data), range(8)))
        self.assertTrue(all(item == receipts[0] for item in receipts))
        self.assertEqual(len(receipts[0]["records"]), 1)
        contradiction = self.envelope(run, failed=True)
        blocked = self.record(contradiction)
        self.assertEqual((blocked["status"], len(blocked["records"])), ("conflicting-evidence", 2))
        self.assertEqual(self.record(contradiction), blocked)
        self.assertEqual(self.record(data), blocked)
        self.assertEqual(inspect_evidence(self.db, run["action_id"]), blocked)

    def test_tampered_record_is_rejected(self):
        run = self.action()
        self.record(self.envelope(run))
        self.record(self.envelope(run, failed=True))
        with sqlite3.connect(self.db) as db:
            history = json.loads(db.execute("SELECT history FROM governed_gage_evidence").fetchone()[0])
            history["records"].pop()
            db.execute("UPDATE governed_gage_evidence SET history=?", (canonical(history),))
        with self.assertRaisesRegex(ValueError, "history failed verification"):
            inspect_evidence(self.db, run["action_id"])

    def test_misleading_fixture_replays_across_processes_without_any_provider(self):
        run = self.action()
        action_id = run["action_id"]
        envelope = self.root / "evidence.json"
        envelope.write_text(json.dumps(self.envelope(run, failed=True)), encoding="utf-8")

        def cli(*args):
            return subprocess.run(
                [sys.executable, "-m", "apps.personal", "--db", self.db, *args],
                cwd=ROOT,
                env={**os.environ, "PATH": ""},
                capture_output=True,
                timeout=15,
            )

        missing = cli("inspect-evidence", action_id)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stdout)["status"], "missing-evidence")
        imported = cli("record-evidence", action_id, envelope, "--session", SESSION, "--call", CALL)
        self.assertEqual(imported.returncode, 2, imported.stderr)
        result = json.loads(imported.stdout)
        self.assertEqual(result["status"], "tool-error-conflicts-with-claim")
        self.assertEqual(result["records"][0]["evidence"]["observation"]["output_sha256"], FIXTURE_ERROR_SHA256)
        replayed = cli("inspect-evidence", action_id)
        self.assertEqual(replayed.returncode, 2)
        self.assertEqual(replayed.stdout, imported.stdout)
        self.assertEqual(inspect_action(self.db, action_id), run)
