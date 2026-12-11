"""vlooplib.autonomy: the task autonomy mode read from agent-worktree's session state (D1, D4)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers as h  # noqa: E402

from vlooplib import autonomy  # noqa: E402

ROOT = "root-sid-1"


class CurrentTest(h.HermeticCase):
    def setUp(self):
        super().setUp()
        self.wt = self.tmp / "wt-state"
        os.environ["AGENT_WORKTREE_STATE_DIR"] = str(self.wt)

    def test_modes_round_trip(self):
        for mode in ("interactive", "auto", "full-auto"):
            with self.subTest(mode=mode):
                h.write_task_autonomy(self.wt, ROOT, mode)
                self.assertEqual(autonomy.current(session_id=ROOT), mode)

    def test_lazy_task_without_repos_is_active(self):
        h.write_task_autonomy(self.wt, ROOT, "auto", repos=[])
        self.assertEqual(autonomy.current(session_id=ROOT), "auto")
        h.write_task_autonomy(self.wt, ROOT, "full-auto", repos=[{"root": "/x"}])
        self.assertEqual(autonomy.current(session_id=ROOT), "full-auto")

    def test_degrades_to_interactive(self):
        sessions = self.wt / "sessions"
        cases = {
            "no field": lambda: h.write_task_autonomy(self.wt, ROOT, None),
            "unknown value": lambda: h.write_task_autonomy(self.wt, ROOT, "turbo"),
            "finished": lambda: h.write_task_autonomy(self.wt, ROOT, "auto", status="finished"),
            "repos not a list": lambda: (sessions / f"{ROOT}.json").write_text(
                '{"status": "active", "repos": {}, "autonomy": "auto"}'),
            "broken json": lambda: (sessions / f"{ROOT}.json").write_text("{nope"),
            "not an object": lambda: (sessions / f"{ROOT}.json").write_text('["auto"]'),
            "missing file": lambda: (sessions / f"{ROOT}.json").unlink(),
        }
        for name, prepare in cases.items():
            with self.subTest(case=name):
                h.write_task_autonomy(self.wt, ROOT, "auto")
                prepare()
                self.assertEqual(autonomy.current(session_id=ROOT), "interactive")

    def test_invalid_or_missing_sid(self):
        h.write_task_autonomy(self.wt, "ok", "auto")
        (self.wt / "x.json").write_text('{"status": "active", "repos": [], "autonomy": "auto"}')
        for sid in ("../x", "..", ".", "a/b", "", None, "x" * 201):
            with self.subTest(sid=sid):
                self.assertEqual(autonomy.current(env={"AGENT_WORKTREE_STATE_DIR": str(self.wt)}, session_id=sid),
                                 "interactive")
        self.assertEqual(autonomy.current(env={"AGENT_WORKTREE_STATE_DIR": str(self.wt)}, session_id="ok"), "auto")

    def test_root_resolution_order(self):
        h.write_task_autonomy(self.wt, "herdr-root", "full-auto")
        h.write_task_autonomy(self.wt, "given", "auto")
        h.write_task_autonomy(self.wt, "claude", "interactive")
        base = {"AGENT_WORKTREE_STATE_DIR": str(self.wt)}
        both = {**base, "HERDR_ROOT_SESSION_ID": "herdr-root", "CLAUDE_CODE_SESSION_ID": "claude"}
        self.assertEqual(autonomy.current(env=both, session_id="given"), "full-auto")
        self.assertEqual(autonomy.current(env={**base, "CLAUDE_CODE_SESSION_ID": "claude"}, session_id="given"), "auto")
        h.write_task_autonomy(self.wt, "claude", "auto")
        self.assertEqual(autonomy.current(env={**base, "CLAUDE_CODE_SESSION_ID": "claude"}), "auto")
        self.assertEqual(autonomy.current(env=base), "interactive")

    def test_reads_process_env_by_default(self):
        h.write_task_autonomy(self.wt, "herdr-root", "full-auto")
        os.environ["HERDR_ROOT_SESSION_ID"] = "herdr-root"
        self.assertEqual(autonomy.current(session_id="child"), "full-auto")
        self.assertEqual(autonomy.current(), "full-auto")

    def test_state_dir_resolution(self):
        xdg = self.tmp / "xdg"
        h.write_task_autonomy(xdg / "agent-worktree", ROOT, "auto")
        self.assertEqual(autonomy.current(env={"XDG_STATE_HOME": str(xdg)}, session_id=ROOT), "auto")
        self.assertEqual(autonomy.current(env={"XDG_STATE_HOME": str(xdg), "AGENT_WORKTREE_STATE_DIR": str(self.wt)},
                                          session_id=ROOT), "interactive", "the explicit dir wins over XDG")
        h.write_task_autonomy(self.home / ".local" / "state" / "agent-worktree", ROOT, "full-auto")
        self.assertEqual(autonomy.current(env={}, session_id=ROOT), "full-auto")
        self.assertEqual(Path(autonomy.state_dir({})),
                         Path(os.path.realpath(self.home / ".local" / "state" / "agent-worktree")))

    def test_is_auto(self):
        self.assertEqual([autonomy.is_auto(m) for m in ("interactive", "auto", "full-auto", None, "turbo")],
                         [False, True, True, False, False])

    def test_scrubbed_by_hermetic_env(self):
        self.assertIn("AGENT_WORKTREE_", h.SCRUB_PREFIXES)
        env = h.hermetic_env(self.tmp, {"AGENT_WORKTREE_STATE_DIR": "/real", "PATH": "/bin"})
        self.assertNotIn("AGENT_WORKTREE_STATE_DIR", env)


if __name__ == "__main__":
    unittest.main()
