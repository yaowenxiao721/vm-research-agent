#!/usr/bin/env python3
"""Offline tests for V2 supervisor lifecycle / handoff / failure semantics."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SUPERVISOR_SRC = REPO_ROOT / "scripts" / "supervisor.py"
FAKE_SRC = REPO_ROOT / "tests" / "fake_claude.py"


def wait_for(predicate, timeout=10.0, interval=0.05):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


class Workspace:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="vmr-supervisor-test-")
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "prompts").mkdir()
        (self.root / "acceptance").mkdir()
        (self.root / "primitives").mkdir()
        (self.root / ".claude").mkdir()
        shutil.copy2(SUPERVISOR_SRC, self.root / "scripts" / "supervisor.py")
        shutil.copy2(FAKE_SRC, self.root / "fake_claude.py")
        for rel, content in {
            "TASK.md": "# TASK\n\nfrozen contract\n",
            "CLAUDE.md": "# CLAUDE\n\ninstructions\n",
            "run.sh": "#!/usr/bin/env bash\nexit 0\n",
            "acceptance/check.sh": "#!/usr/bin/env bash\nexit 0\n",
            "acceptance/ACCEPTANCE.md": "# acceptance\n",
            "scripts/ctl.sh": "#!/usr/bin/env bash\nexit 0\n",
            "scripts/log.py": "# log\n",
            "scripts/log.sh": "#!/usr/bin/env bash\nexit 0\n",
            "prompts/boot.md": "BOOT PROMPT\n",
            "prompts/continue.md": "CONTINUE PROMPT\n",
            "prompts/settle.md": "SETTLE PROMPT\n",
            "prompts/smoke-boot.md": "SMOKE BOOT\n",
            "prompts/smoke-continue.md": "SMOKE CONTINUE\n",
            "GAPS.md": "# GAPS\n",
            "CHAIN.md": "# CHAIN\n",
            "ledger.jsonl": "",
            "primitives/INDEX.md": "# INDEX\n",
        }.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

    def cleanup(self):
        self.tmp.cleanup()

    def install_wb(self):
        shutil.copytree(
            REPO_ROOT / "wb_lib",
            self.root / "wb_lib",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        (self.root / "tools").mkdir(exist_ok=True)
        shutil.copy2(REPO_ROOT / "tools" / "wb.py", self.root / "tools" / "wb.py")

    def env(self, scenario: str, **extra):
        env = os.environ.copy()
        env.update(
            {
                "CLAUDE_BIN": str(self.root / "fake_claude.py"),
                "VMR_FAKE_DIR": str(self.root / "runs" / "fake"),
                "VMR_FAKE_SCENARIO": scenario,
                "VMR_DISK_MIN_KB": "0",
                "VMR_POLL_INTERVAL": "0.05",
                "VMR_TRUST_CHECK_INTERVAL": "0.2",
                "VMR_TERMINATE_GRACE": "0.5",
                "VMR_API_BACKOFF_BASE": "0.2",
                "VMR_API_MAX_BACKOFF": "0.2",
                "VMR_SETTLE_SECONDS": "0",
                "TURN_TIMEOUT": "30",
                "PROMPT_DIR": "prompts",
            }
        )
        env.update(extra)
        return env

    def start(self, scenario: str, budget: float = 1.0, **extra_env):
        return subprocess.Popen(
            [sys.executable, str(self.root / "scripts" / "supervisor.py"), "run", str(budget)],
            cwd=str(self.root),
            env=self.env(scenario, **extra_env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def ctl(self, *args, scenario="happy"):
        return subprocess.run(
            [sys.executable, str(self.root / "scripts" / "supervisor.py"), "ctl", *args],
            cwd=str(self.root),
            env=self.env(scenario),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def state(self):
        path = self.root / "runs" / "supervisor" / "state.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def journal(self):
        path = self.root / "runs" / "supervisor" / "journal.jsonl"
        out = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line))
        return out

    def calls(self):
        path = self.root / "runs" / "fake" / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def log_text(self):
        logs = list((self.root / "runs").glob("runner-*.log"))
        return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in logs)

    def stop_process(self, proc):
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        try:
            out, _ = proc.communicate(timeout=2)
        except Exception:
            out = ""
        return out


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def finish(self, proc, timeout=15):
        out, _ = proc.communicate(timeout=timeout)
        if proc.returncode != 0:
            self.fail(f"supervisor rc={proc.returncode}\nlog:\n{self.ws.log_text()}\nout:\n{out}")
        return out

    def test_happy_path_new_leg_fresh_session_and_submit(self):
        proc = self.ws.start("happy")
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        self.assertEqual(st["leg"], 2)
        self.assertFalse(st["handoff_missing"])
        self.assertEqual(st["last_handoff"], "HANDOFF-fake.md")
        self.assertTrue((self.ws.root / ".alldone").exists())
        self.assertFalse((self.ws.root / ".stop").exists())

        calls = self.ws.calls()
        self.assertEqual(len(calls), 3)
        self.assertIsNone(calls[0]["resume"])
        self.assertEqual(calls[1]["resume"], "sess-1")
        self.assertIsNone(calls[2]["resume"])
        self.assertNotEqual(calls[0]["args"], calls[2]["args"])
        events = [r["event"] for r in self.ws.journal()]
        self.assertIn("leg_start", events)
        self.assertIn("leg_end", events)
        self.assertIn("submitted", events)

    def test_missing_handoff_warns_but_does_not_block_leg_end(self):
        proc = self.ws.start("missing-handoff")
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        self.assertEqual(st["leg"], 2)
        self.assertTrue(st["handoff_missing"])
        self.assertTrue(st["checkpoint_missing"])
        leg_end = [r for r in self.ws.journal() if r["event"] == "leg_end"][0]
        self.assertFalse(leg_end["data"]["handoff_ok"])
        self.assertFalse(leg_end["data"]["checkpoint_ok"])
        self.assertTrue(leg_end["data"]["checkpoint_problems"])

    def test_leg_max_runs_settle_then_forces_new_leg_and_auto_handoff(self):
        self.ws.install_wb()
        proc = self.ws.start(
            "leg-max",
            VMR_LEG_MAX_SECONDS="0.8",
            VMR_LEG_SETTLE_TIMEOUT="5",
        )
        self.finish(proc, timeout=20)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        self.assertEqual(st["leg"], 2)
        self.assertFalse(st["handoff_missing"])
        self.assertTrue(st["handoff_auto"])
        self.assertEqual(st["last_checkpoint"], "state/checkpoint.json")
        handoff = self.ws.root / st["last_handoff"]
        self.assertTrue(handoff.is_file())
        text = handoff.read_text(encoding="utf-8")
        self.assertIn("自动生成视图", text)
        self.assertIn("leg max auto handoff hypothesis", text)

        calls = self.ws.calls()
        resumes = [c["resume"] for c in calls]
        self.assertIsNone(resumes[0])
        self.assertIn("sess-1", resumes)
        self.assertTrue(any("SETTLE PROMPT" in c["prompt_head"] for c in calls))
        self.assertEqual(resumes[-1], None)  # fresh session on forced new leg
        events = [r["event"] for r in self.ws.journal()]
        self.assertIn("leg_settle_start", events)
        leg_end = [r for r in self.ws.journal() if r["event"] == "leg_end"][0]
        self.assertEqual(leg_end["data"]["reason"], "leg_max")
        self.assertTrue(leg_end["data"]["handoff_ok"])
        self.assertTrue(leg_end["data"]["handoff_auto"])
        self.assertTrue(leg_end["data"]["checkpoint_ok"])
        self.assertTrue(leg_end["data"]["checkpoint_fresh"])

    def test_long_api_wait_starts_new_leg_instead_of_resuming_session(self):
        proc = self.ws.start(
            "api-fail-newleg",
            VMR_API_WAIT_NEW_LEG_SECONDS="0.3",
            VMR_API_BACKOFF_BASE="0.4",
            VMR_API_MAX_BACKOFF="0.4",
        )
        self.finish(proc, timeout=15)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        self.assertEqual(st["leg"], 2)
        calls = self.ws.calls()
        self.assertEqual(len(calls), 2)
        self.assertIsNone(calls[0]["resume"])
        self.assertIsNone(calls[1]["resume"])  # not "sess-api-newleg"
        leg_end = [r for r in self.ws.journal() if r["event"] == "leg_end"][0]
        self.assertEqual(leg_end["data"]["reason"], "api_wait")
        events = [r["event"] for r in self.ws.journal()]
        self.assertIn("api_wait_new_leg", events)

    def test_pause_cancels_turn_and_resume_uses_same_session(self):
        proc = self.ws.start("pause")
        marker = self.ws.root / "runs" / "fake" / "pause_slept"
        self.assertTrue(wait_for(marker.exists, timeout=10), self.ws.log_text())
        r = self.ws.ctl("pause", "test pause")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(wait_for(lambda: self.ws.state()["status"] == "PAUSED", timeout=10), self.ws.log_text())
        self.assertTrue(wait_for(lambda: self.ws.state().get("child") is None, timeout=10), self.ws.log_text())
        self.assertIsNone(proc.poll())
        time.sleep(0.5)
        self.assertEqual(self.ws.state()["status"], "PAUSED")
        self.assertEqual(len(self.ws.calls()), 2)

        r = self.ws.ctl("resume")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        calls = self.ws.calls()
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1]["resume"], "sess-1")
        self.assertEqual(calls[2]["resume"], "sess-1")
        self.assertIn("PAUSED", self.ws.log_text())

    def test_api_error_enters_waiting_state_and_retry_resumes_session(self):
        proc = self.ws.start("api-fail")
        self.assertTrue(wait_for(lambda: self.ws.state()["status"] == "WAITING_API", timeout=10), self.ws.log_text())
        st = self.ws.state()
        self.assertEqual(st["waiting_reason"], "quota")
        self.assertEqual(st["api_failures"], 1)
        self.assertIsNone(proc.poll())
        self.assertNotIn("API Error", self.ws.log_text())  # never dump full error; redaction

        r = self.ws.ctl("retry")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        calls = self.ws.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["resume"], "sess-api")

    def test_restart_resumes_stored_session_and_clears_stale_child(self):
        now = time.time()
        state = {
            "version": 2,
            "status": "RUNNING",
            "seq": 0,
            "created_at": now,
            "updated_at": now,
            "started_at": now,
            "budget_hours": 1.0,
            "deadline_at": now + 3600,
            "extra_args": [],
            "leg": 1,
            "session_id": "sess-old",
            "leg_started_at": now,
            "child": {"pid": 9999999, "pgid": None, "start_time": None, "kind": "continue", "leg": 1},
            "trust_initialized": False,
        }
        sup = self.ws.root / "runs" / "supervisor"
        sup.mkdir(parents=True)
        (sup / "state.json").write_text(json.dumps(state), encoding="utf-8")
        proc = self.ws.start("resume-old")
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        calls = self.ws.calls()
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(calls[0]["resume"], "sess-old")
        events = [r["event"] for r in self.ws.journal()]
        self.assertIn("stale_child_cleared", events)

    def test_halt_is_not_deleted_and_blocks_restart_until_removed(self):
        (self.ws.root / ".halt").write_text("human stop\n")
        proc = self.ws.start("submit-now")
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "STOPPED")
        self.assertEqual(st["stop_reason"], "human_halt")
        self.assertTrue((self.ws.root / ".halt").exists())
        self.assertEqual(self.ws.calls(), [])

        proc = self.ws.start("submit-now")
        self.finish(proc)
        self.assertEqual(self.ws.state()["status"], "STOPPED")
        self.assertEqual(self.ws.calls(), [])

        (self.ws.root / ".halt").unlink()
        proc = self.ws.start("submit-now")
        self.finish(proc)
        st = self.ws.state()
        self.assertEqual(st["status"], "SUBMITTED")
        self.assertEqual(len(self.ws.calls()), 1)

    def test_protected_file_change_stops_trust_violation(self):
        proc = self.ws.start("sleep")
        marker = self.ws.root / "runs" / "fake" / "started"
        self.assertTrue(wait_for(marker.exists, timeout=10), self.ws.log_text())
        with open(self.ws.root / "TASK.md", "a", encoding="utf-8") as fh:
            fh.write("tampered\n")
        self.assertTrue(wait_for(lambda: self.ws.state()["status"] == "STOPPED", timeout=10), self.ws.log_text())
        st = self.ws.state()
        self.assertEqual(st["stop_reason"], "trust_violation")
        self.assertIn("TASK.md", st.get("trust_changed", []))
        self.finish(proc)

        # 未重置信任根时再次启动仍拒绝运行
        proc2 = self.ws.start("submit-now")
        self.finish(proc2)
        self.assertEqual(self.ws.state()["status"], "STOPPED")
        self.assertEqual(self.ws.state()["stop_reason"], "trust_violation")

        # 人工确认后 trust-reset 消除违规状态并允许新 run
        r = self.ws.ctl("trust-reset")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.ws.state()["stop_reason"], "trust_reset")
        proc3 = self.ws.start("submit-now")
        self.finish(proc3)
        self.assertEqual(self.ws.state()["status"], "SUBMITTED")

    def test_single_instance_lock(self):
        proc = self.ws.start("sleep")
        marker = self.ws.root / "runs" / "fake" / "started"
        self.assertTrue(wait_for(marker.exists, timeout=10), self.ws.log_text())
        proc2 = self.ws.start("submit-now")
        out, _ = proc2.communicate(timeout=10)
        self.assertNotEqual(proc2.returncode, 0)
        self.assertIn("already running", out.lower())
        r = self.ws.ctl("stop", "cleanup")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.finish(proc, timeout=15)
        self.assertEqual(self.ws.state()["status"], "STOPPED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
