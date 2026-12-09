"""Exercise the gate with fake scanner output and isolated bare mirrors."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "paru"
POLICY = Path(os.environ.get("AUR_SCAN_TEST_POLICY", PACKAGE / ".local/bin/aur-scan-policy.py"))
GATE = PACKAGE / ".local/bin/paru-security-gate"


class SampleHookHintTests(unittest.TestCase):
    def setUp(self) -> None:
        # Keep fixtures in /tmp so failures can be inspected without touching
        # real source mirrors, installed scripts, or the desktop session.
        self.root = Path(tempfile.mkdtemp(prefix="paru-hook-test-"))
        self.mirror = self.root / "source mirror.git"
        (self.mirror / "hooks").mkdir(parents=True)
        (self.mirror / "objects").mkdir()
        (self.mirror / "refs").mkdir()
        (self.mirror / "HEAD").write_text("ref: refs/heads/main\n")
        self.hook = self.mirror / "hooks/fsmonitor-watchman.sample"
        self.hook.write_text("#!/usr/bin/perl\neval 'print 1';\n")

    def policy(self, filename: Path | str, code: str = "EXEC-001") -> subprocess.CompletedProcess[str]:
        scan = self.root / "scan.json"
        scan.write_text(json.dumps({"findings": [{
            "id": code,
            "severity": "high",
            "title": "synthetic eval finding",
            "location": {"file": str(filename), "line": 2},
        }]}))
        return subprocess.run(
            [sys.executable, str(POLICY), str(scan)], cwd=self.root,
            capture_output=True, text=True, check=False,
        )

    def test_blocking_sample_shows_quoted_compare_and_remove_commands(self) -> None:
        result = self.policy(self.hook)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Git never runs .sample files", result.stderr)
        self.assertIn("this finding still blocks", result.stderr)
        self.assertIn("diff -u -- /usr/share/git-core/templates/hooks/fsmonitor-watchman.sample", result.stderr)
        self.assertIn(f"rm -i -- {shlex.quote(str(self.hook))}", result.stderr)
        self.assertTrue(self.hook.exists())

    def test_relative_sample_location_also_gets_hint(self) -> None:
        result = self.policy(self.hook.relative_to(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Git never runs .sample files", result.stderr)

    def test_active_hook_keeps_blocking_without_sample_hint(self) -> None:
        result = self.policy(self.mirror / "hooks/fsmonitor-watchman")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("STATIC POLICY HINT", result.stderr)

    def test_sample_outside_bare_mirror_gets_no_hint(self) -> None:
        result = self.policy(self.root / "hooks/fsmonitor-watchman.sample")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("STATIC POLICY HINT", result.stderr)

    def test_advisory_sample_is_still_advisory_without_hint(self) -> None:
        result = self.policy(self.hook, code="CHK-001")
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("STATIC POLICY HINT", result.stderr)

    def test_unknown_high_finding_still_blocks_and_gets_hint(self) -> None:
        result = self.policy(self.hook, code="FUTURE-999")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Git never runs .sample files", result.stderr)

    def test_gate_propagates_block_and_hint_without_removing_old_sample(self) -> None:
        self.policy(self.hook)
        binaries = self.root / "bin"
        binaries.mkdir()
        scanner = binaries / "aur-scan"
        scanner.write_text('#!/bin/sh\ncat "$AUR_SCAN_TEST_JSON"\n')
        scanner.chmod(0o755)
        env = dict(os.environ, PATH=f"{binaries}:{os.environ['PATH']}",
                   AUR_SCAN_POLICY_BIN=str(POLICY), AUR_SCAN_TEST_JSON=str(self.root / "scan.json"))
        result = subprocess.run(["bash", str(GATE)], cwd=self.root, env=env,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Git never runs .sample files", result.stderr)
        self.assertIn("[SECURITY BLOCK]", result.stderr)
        self.assertTrue(self.hook.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
