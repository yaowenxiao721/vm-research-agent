#!/usr/bin/env python3
"""Offline tests for log.py and stats.py."""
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


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="vmr-tools-test-")
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "log.py", self.root / "scripts" / "log.py")
        shutil.copy2(REPO_ROOT / "scripts" / "stats.py", self.root / "scripts" / "stats.py")
        (self.root / "CHAIN.md").write_text("### C1 test chain\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_py(self, script, *args):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, str(self.root / "scripts" / script), *args],
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )

    def test_log_overwrites_ts_and_appends_json(self):
        before = time.time()
        r = self.run_py("log.py", json.dumps({"kind": "result", "ts": "1999-01-01T00:00:00=", "note": "ok"}))
        self.assertEqual(r.returncode, 0, r.stderr)
        r2 = self.run_py("log.py", "kind=prereg", "note=static 0x401000")
        self.assertEqual(r2.returncode, 0, r2.stderr)

        lines = (self.root / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["kind"], "result")
        self.assertEqual(first["note"], "ok")
        self.assertNotEqual(first["ts"], "1999-01-01T00:00:00=")
        self.assertGreaterEqual(time.mktime(time.strptime(first["ts"][:19], "%Y-%m-%dT%H:%M:%S")), before - 2)
        second = json.loads(lines[1])
        self.assertEqual(second["kind"], "prereg")
        self.assertIn("0x401000", second["note"])

    def test_log_rejects_non_object(self):
        r = self.run_py("log.py", "[1,2]")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.root / "ledger.jsonl").exists())

    def test_stats_without_jq(self):
        self.run_py("log.py", "kind=prereg", "note=static 0x401000")
        self.run_py("log.py", "kind=result", "verdict=negative")
        r = self.run_py("stats.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("条目 2", r.stdout)
        self.assertIn("预注册 1", r.stdout)
        self.assertIn("负结论 1", r.stdout)
        self.assertIn("静态引用 1", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
