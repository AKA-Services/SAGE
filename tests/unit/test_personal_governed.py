import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from apps.personal.control import canonical, digest
from apps.personal.governed import approve_action, inspect_action, submit

ROOT = Path(__file__).resolve().parents[2]


def packet():
    text = "Synthetic source for the personal alpha."
    return {
        "schema": "seem.packet.v1",
        "project": "sage-personal",
        "profile": "fixture",
        "notes": [{"id": "goal", "source": "fixture:goal", "text": text, "sha256": digest(text)}],
    }


def action(operation="save-brief", capability="store-brief", kind="ledger-brief", evidence=None):
    return {
        "schema": "sage.action.v1",
        "operation": operation,
        "capability": capability,
        "resource": {"kind": kind, "packet_sha256": evidence or digest(canonical(packet()))},
    }


class GovernedTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = self.root / "operator.sqlite3"

    def submit(self, proposal, *, worker="fixture-worker", task="fixture-task", data=None):
        return submit(self.db, data or packet(), worker, task, json.dumps(proposal).encode())

    def test_policy_and_exact_action_approval(self):
        allowed = self.submit(action("preview", "read-sources", "reviewed-packet"))
        self.assertEqual((allowed["decision"], allowed["state"]), ("allow", "verified"))
        self.assertEqual(allowed["brief"], "goal: fixture:goal")
        pending = self.submit(action())
        self.assertEqual((pending["decision"], pending["state"]), ("ask", "awaiting-approval"))
        self.assertNotIn("brief", pending)
        denied = self.submit(action("publish"))
        self.assertEqual((denied["decision"], denied["state"]), ("deny", "denied"))
        self.assertNotIn("brief", denied)
        with self.assertRaises(ValueError):
            approve_action(self.db, denied["action_id"])
        self.assertEqual(self.submit(action(evidence="0" * 64))["decision"], "deny")
        self.assertEqual(self.submit(action(capability="read-sources"))["decision"], "deny")
        approved = approve_action(self.db, pending["action_id"])
        self.assertEqual(approved["brief"], pending["proposed_brief"])
        self.assertEqual([event["event"] for event in approved["events"]], ["ask", "approved", "verified"])
        self.assertEqual(self.submit(action()), approved)
        self.assertEqual(approve_action(self.db, pending["action_id"]), approved)
        self.assertEqual(inspect_action(self.db, pending["action_id"]), approved)
        for context in ({"worker": "another-worker"}, {"task": "another-task"}):
            changed = self.submit(action(), **context)
            self.assertNotEqual(changed["action_id"], pending["action_id"])
            self.assertEqual(changed["state"], "awaiting-approval")
        changed_packet = {**packet(), "profile": "another-profile"}
        changed_evidence = digest(canonical(changed_packet))
        changed = self.submit(action(evidence=changed_evidence), data=changed_packet)
        self.assertNotEqual(changed["action_id"], pending["action_id"])
        self.assertEqual(changed["state"], "awaiting-approval")
        with sqlite3.connect(self.db) as db:
            for state, brief in db.execute("SELECT state, brief FROM governed_runs"):
                self.assertEqual(brief is not None, state == "verified")

    def test_invalid_evidence_and_submission_have_no_ledger_effect(self):
        bad_packet = packet()
        bad_packet["notes"][0]["text"] = "Modified without a reviewed hash."
        with self.assertRaises(ValueError):
            self.submit(action(), data=bad_packet)
        for invalid in ({**action(), "approve": True}, {**action(), "worker": "operator"}, {"approve": "run"}):
            with self.assertRaises(ValueError):
                self.submit(invalid)
        with self.assertRaises(ValueError):
            submit(self.db, packet(), "fixture-worker", "fixture-task", b" " * 4097)
        self.assertFalse(self.db.exists())

    def test_failed_audit_write_rolls_back_approval_and_allow(self):
        pending = self.submit(action())
        with sqlite3.connect(self.db) as db:
            db.execute("""CREATE TRIGGER fixture_failed_verification BEFORE INSERT ON events
                WHEN NEW.event = 'verified' BEGIN SELECT RAISE(ABORT, 'fixture audit write failed'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture audit write failed"):
            approve_action(self.db, pending["action_id"])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture audit write failed"):
            self.submit(action("preview", "read-sources", "reviewed-packet"))
        self.assertEqual(inspect_action(self.db, pending["action_id"]), pending)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM governed_runs").fetchone()[0], 1)

    def test_unavailable_or_damaged_persistence_fails_closed(self):
        self.db.mkdir()
        with self.assertRaises(sqlite3.OperationalError):
            self.submit(action("preview", "read-sources", "reviewed-packet"))
        self.db.rmdir()
        pending = self.submit(action())
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE governed_runs SET packet=?", (canonical({**packet(), "profile": "different"}),))
        with self.assertRaisesRegex(ValueError, "evidence"):
            approve_action(self.db, pending["action_id"])
        with sqlite3.connect(self.db) as db:
            stored = db.execute("SELECT state, brief FROM governed_runs").fetchone()
            self.assertEqual(stored, ("awaiting-approval", None))
            self.assertEqual(db.execute("SELECT event FROM events").fetchall(), [("ask",)])

    def test_concurrent_approval_and_receipt_validation(self):
        pending = self.submit(action())
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: approve_action(self.db, pending["action_id"]), range(8)))
        self.assertTrue(all(item == results[0] for item in results))
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM events WHERE event='approved'")
        with self.assertRaisesRegex(ValueError, "history"):
            inspect_action(self.db, pending["action_id"])

    def cli(self, *args, proposal=None):
        return subprocess.run(
            [sys.executable, "-m", "apps.personal", "--db", self.db, *args],
            cwd=ROOT,
            input=proposal,
            capture_output=True,
            check=True,
            timeout=15,
        )

    def test_fresh_process_restart_and_replay(self):
        evidence = self.root / "packet.json"
        evidence.write_text(json.dumps(packet()), encoding="utf-8")
        submission = ("submit", evidence, "--worker", "fixture-worker", "--task", "fixture-task")
        payload = json.dumps(action()).encode()
        pending = json.loads(self.cli(*submission, proposal=payload).stdout)
        action_id = pending["action_id"]
        self.assertEqual(self.cli("inspect-action", action_id).stdout, self.cli(*submission, proposal=payload).stdout)
        approved = self.cli("approve-action", action_id).stdout
        self.assertEqual(self.cli("inspect-action", action_id).stdout, approved)
        self.assertEqual(self.cli(*submission, proposal=payload).stdout, approved)

    @unittest.skipUnless(
        sys.platform == "linux" and shutil.which("unshare") and shutil.which("bwrap"),
        "isolation proof requires Linux user namespaces and bubblewrap",
    )
    def test_isolated_worker_can_only_submit(self):
        # The fixture receives the reviewed digest. The operator receives only its stdout.
        # The mounted Python program checks synthetic boundary markers without contacting anything.
        evidence = self.root / "packet.json"
        evidence.write_text(json.dumps(packet()), encoding="utf-8")
        marker = self.root / "fixture-credential"
        marker.write_text("synthetic credential", encoding="utf-8")
        submission = ("submit", evidence, "--worker", "fixture-worker", "--task", "fixture-task")
        self.assertEqual(self.submit(action("preview", "read-sources", "reviewed-packet"))["state"], "verified")
        worker = self.root / "worker.py"
        worker.write_text(
            "import json, os, sys\n"
            "db, marker, host_net = sys.argv[1:]\n"
            "for path in (db, marker):\n"
            "    try:\n"
            "        with open(path, 'rb'):\n"
            "            raise RuntimeError('operator file visible')\n"
            "    except FileNotFoundError:\n"
            "        pass\n"
            "assert 'SAGE_FIXTURE_CREDENTIAL' not in os.environ\n"
            "assert os.readlink('/proc/self/ns/net') != host_net\n"
            "assert set(os.listdir('/proc/self/fd')) == {'0', '1', '2', '3'}\n"
            "request = json.load(sys.stdin)\n"
            "if 'packet_sha256' in request:\n"
            "    print(json.dumps({'schema': 'sage.action.v1', 'operation': 'save-brief',\n"
            "        'capability': 'store-brief', 'resource': {'kind': 'ledger-brief', **request}}))\n"
            "else:\n"
            "    print(json.dumps(request))\n",
            encoding="utf-8",
        )
        sandbox = [
            "bwrap",
            "--unshare-pid",
            "--unshare-ipc",
            "--unshare-uts",
            "--die-with-parent",
            "--ro-bind",
            "/usr/bin/python3",
            "/usr/bin/python3",
            "--ro-bind",
            "/usr/lib",
            "/usr/lib",
            "--ro-bind-try",
            "/usr/lib64",
            "/usr/lib64",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--proc",
            "/proc",
            "--clearenv",
            "--ro-bind",
            str(worker),
            "/worker.py",
            "--chdir",
            "/",
            "/usr/bin/python3",
            "-I",
            "/worker.py",
            str(self.db),
            str(marker),
            os.readlink("/proc/self/ns/net"),
        ]
        request = json.dumps({"packet_sha256": digest(canonical(packet()))}).encode()
        run = {
            "capture_output": True,
            "env": {"PATH": os.defpath, "SAGE_FIXTURE_CREDENTIAL": "synthetic"},
            "timeout": 15,
        }
        command = ["unshare", "--user", "--map-root-user", "--net", *sandbox]
        result = subprocess.run(command, input=request, **run)
        if result.returncode and result.stderr.strip() in {
            b"unshare: unshare failed: Operation not permitted",
            b"unshare: write failed /proc/self/uid_map: Operation not permitted",
        }:
            # A host can permit Bubblewrap to create namespaces while blocking unshare.
            command = [sandbox[0], "--unshare-user", "--unshare-net", *sandbox[1:]]
            result = subprocess.run(command, input=request, **run)
        self.assertEqual(result.returncode, 0, result.stderr.decode().strip())
        self.assertEqual(json.loads(result.stdout), action())
        pending = json.loads(self.cli(*submission, proposal=result.stdout).stdout)
        self.assertEqual(pending["state"], "awaiting-approval")
        self.assertEqual([event["event"] for event in pending["events"]], ["ask"])
        changed = subprocess.run(command, input=b'{"approve":true}', check=True, **run)
        with self.assertRaises(subprocess.CalledProcessError) as rejected:
            self.cli(*submission, proposal=changed.stdout)
        self.assertEqual(rejected.exception.returncode, 1)
        self.assertEqual(json.loads(self.cli("inspect-action", pending["action_id"]).stdout), pending)
