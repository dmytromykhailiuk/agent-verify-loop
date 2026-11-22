"""`vloop sync-prep`: the vault-sync task file after a pass, its skips and the merge into a full retro task."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakevault  # noqa: E402
from helpers import HermeticCase  # noqa: E402

from vlooplib import util, vaultsync  # noqa: E402
from vlooplib.integrations import vault  # noqa: E402

RUN = "20260101-aaaaaa"
GUARD = {"conventions": [{"link": "toy/conventions/log", "title": "Log", "kind": "convention", "level": "must",
                          "rule": "use the logger", "scope_match": [], "status": "active"}]}


class SyncCase(HermeticCase):
    def setUp(self):
        super().setUp()
        vault.reset_cache()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.rd = util.state_dir() / "runs" / RUN
        att = self.rd / "attempt-2"
        att.mkdir(parents=True)
        (att / "diff.patch").write_text("diff --git a/src/a.py b/src/a.py\n")
        (att / "diff.numstat.json").write_text(json.dumps({
            "rows": [{"path": "src/a.py"}, {"path": "README.md"}], "source_files": ["src/a.py"]}))
        (att / "judge.json").write_text(json.dumps({"verdict": "pass", "findings": [
            {"id": "R1", "severity": "minor", "category": "convention", "title": "naming", "file": "src/a.py",
             "line": 3, "blocking": False, "waived": True}]}))
        (self.rd / "brief.md").write_text("brief")
        self.write_ctx()

    def write_ctx(self, **kw):
        ctx = {"run_id": RUN, "status": "passed", "repo": {"root": str(self.repo), "slug": "toy", "key": "k",
                                                          "branch": "feat"}, "disputes": {"R1": "outdated rule"},
               "waived": [], "user_notes": [], "session_id": None}
        ctx.update(kw)
        (self.rd / "context.json").write_text(json.dumps(ctx))

    def install(self, **cfg):
        fv = fakevault.install(self.tmp / "av", **cfg)
        os.environ["AGENT_VAULT_CLI"] = str(fv.cli)
        vault.reset_cache()
        return fv


class TestSyncPrep(SyncCase):
    def test_task_file_has_the_fields_sync_op_expects(self):
        fv = self.install(version="v2", guardrails=GUARD, covering=[
            {"link": "toy/modules/a", "title": "A", "summary": "about a", "type": "module", "stale": False}])
        out = vaultsync.sync_prep(RUN)
        task = self.rd / "vault-sync" / "task.md"
        self.assertIn(f"sync: vault sync ready · task: {task}", out)
        self.assertIn("next (", out)
        self.assertIn(str(task), out)
        text = task.read_text()
        fields = dict(ln.split(": ", 1) for ln in text.splitlines() if ": " in ln and not ln.startswith(("#", " ")))
        self.assertEqual(fields["run"], RUN)
        self.assertEqual(fields["repo_root"], str(self.repo))
        self.assertEqual(fields["project"], "toy")
        self.assertEqual(fields["branch"], "feat")
        self.assertEqual(fields["vault_cli"], str(fv.cli))
        self.assertEqual(fields["ops"], str(fv.skill_dir / "ops" / "sync.md"))
        self.assertEqual(fields["diff"], str(self.rd / "attempt-2" / "diff.patch"))
        self.assertEqual(fields["brief"], str(self.rd / "brief.md"))
        self.assertIn("  - src/a.py", text)
        self.assertIn("  - README.md", text)
        judge = Path(fields["judge"]).read_text()
        self.assertIn("R1", judge)
        self.assertIn("waived by the user", judge)
        self.assertIn("disputed by the user: outdated rule", judge)
        self.assertEqual(json.loads(Path(fields["covering"]).read_text())[0]["link"], "toy/modules/a")
        self.assertEqual(json.loads(Path(fields["guardrails"]).read_text())["conventions"][0]["link"],
                         "toy/conventions/log")

    def test_reviewer_guardrails_json_is_reused(self):
        self.install(version="v2", guardrails=GUARD)
        (self.rd / "attempt-2" / "guardrails.json").write_text(json.dumps({"conventions": [], "adrs": [{"link": "x"}]}))
        vaultsync.sync_prep(RUN)
        saved = json.loads((self.rd / "vault-sync" / "guardrails.json").read_text())
        self.assertEqual(saved["adrs"], [{"link": "x"}])

    def test_skips_without_vault(self):
        self.assertEqual(vaultsync.sync_prep(RUN), "sync: skipped (no agent-vault)")
        self.assertFalse((self.rd / "vault-sync").exists())

    def test_skips_with_contract_1(self):
        self.install(version="v1")
        self.assertIn("contract 1", vaultsync.sync_prep(RUN))
        self.assertFalse((self.rd / "vault-sync").exists())

    def test_skips_on_schema_1(self):
        self.install(version="v2", guardrails=GUARD, vault_schema=1)
        self.assertEqual(vaultsync.sync_prep(RUN), "sync: skipped (vault needs migration: /vault migrate)")
        self.assertFalse((self.rd / "vault-sync").exists())

    def test_skips_without_repo_vault(self):
        self.install(version="v2")
        self.assertEqual(vaultsync.sync_prep(RUN), "sync: skipped (no vault for this repo)")

    def test_skips_when_disabled_or_not_passed(self):
        self.install(version="v2", guardrails=GUARD)
        Path(os.environ["VERIFY_CONFIG"]).parent.mkdir(parents=True, exist_ok=True)
        Path(os.environ["VERIFY_CONFIG"]).write_text(json.dumps({"vault": {"sync_after_pass": False}}))
        self.assertIn("disabled", vaultsync.sync_prep(RUN))
        Path(os.environ["VERIFY_CONFIG"]).write_text("{}")
        self.write_ctx(status="open")
        self.assertIn("sync runs after a pass", vaultsync.sync_prep(RUN))

    def test_unknown_run(self):
        self.install(version="v2", guardrails=GUARD)
        with self.assertRaises(vaultsync.SyncError):
            vaultsync.sync_prep("nope")


class TestDoctorVaultLine(unittest.TestCase):
    def line(self, **r):
        from vlooplib import setup

        return setup._vault_line({"agent_vault": "/x/av", **r})

    def test_variants(self):
        self.assertIn("not found", self.line(agent_vault=None))
        self.assertIn("need 2", self.line(agent_vault_contract=1))
        self.assertIn("no vault for this repo", self.line(agent_vault_contract=2, vault_schema=None))
        self.assertIn("needs migration", self.line(agent_vault_contract=2, vault_schema=1))
        ok = self.line(agent_vault_contract=2, vault_schema=2)
        self.assertIn("vault schema 2", ok)
        self.assertNotIn("migration", ok)


class TestRetroPlanSync(SyncCase):
    def plan(self):
        from vlooplib import metrics

        self.write_ctx(status="accepted")
        return metrics.retro_plan(RUN)[0]

    def test_full_retro_plan_includes_the_sync_section(self):
        self.install(version="v2", guardrails=GUARD)
        out = self.plan()
        self.assertIn("retro: full", out)
        self.assertIn("sync: included in the retro task", out)
        text = (self.rd / "retro" / "task.md").read_text()
        self.assertEqual(text.count(vaultsync.SECTION_MARK), 1)
        self.assertIn("ops: ", text)

    def test_unexpected_prepare_error_degrades_to_no_sync(self):
        from unittest import mock

        self.install(version="v2", guardrails=GUARD)
        with mock.patch.object(vaultsync, "prepare", side_effect=OSError("disk full")):
            out = self.plan()
        self.assertIn("retro: full", out)
        self.assertIn("sync: skipped (OSError: disk full)", out)
        self.assertNotIn(vaultsync.SECTION_MARK, (self.rd / "retro" / "task.md").read_text())

    def test_sync_prep_after_retro_plan_does_not_rewrite(self):
        self.install(version="v2", guardrails=GUARD)
        self.plan()
        task = self.rd / "retro" / "task.md"
        before = task.read_text()
        mtime = task.stat().st_mtime_ns
        out = vaultsync.sync_prep(RUN)
        self.assertIn("already included in the retro task", out)
        self.assertNotIn("next", out)
        self.assertEqual(task.read_text(), before)
        self.assertEqual(task.stat().st_mtime_ns, mtime)

    def test_sync_prep_with_retro_task_lacking_the_section_is_standalone(self):
        self.install(version="v2", guardrails=GUARD)
        (self.rd / "retro").mkdir()
        (self.rd / "retro" / "task.md").write_text("# Retro task\n")
        (self.rd / "retro" / "plan.json").write_text(json.dumps({"policy": "full"}))
        out = vaultsync.sync_prep(RUN)
        self.assertIn("sync: vault sync ready", out)
        self.assertIn("next (", out)
        self.assertNotIn("merged", out)
        self.assertEqual((self.rd / "retro" / "task.md").read_text(), "# Retro task\n")

    def test_light_retro_keeps_its_own_next_line(self):
        self.install(version="v2", guardrails=GUARD)
        (self.rd / "retro").mkdir()
        (self.rd / "retro" / "task.md").write_text("# Retro task\n")
        (self.rd / "retro" / "plan.json").write_text(json.dumps({"policy": "light"}))
        self.assertIn("next (", vaultsync.sync_prep(RUN))

    def test_sync_prep_before_retro_plan_keeps_the_sync_standalone(self):
        self.install(version="v2", guardrails=GUARD)
        out = vaultsync.sync_prep(RUN)
        self.assertIn("next (", out)
        self.assertTrue(vaultsync.standalone_issued(self.rd))
        plan = self.plan()
        self.assertIn("retro: full", plan)
        self.assertIn("sync: runs separately", plan)
        self.assertNotIn("sync: included", plan)
        self.assertNotIn(vaultsync.SECTION_MARK, (self.rd / "retro" / "task.md").read_text())

    def test_retro_plan_then_sync_prep_runs_the_sync_once(self):
        self.install(version="v2", guardrails=GUARD)
        self.plan()
        self.assertIn("already included", vaultsync.sync_prep(RUN))
        self.assertFalse(vaultsync.standalone_issued(self.rd))
        self.assertEqual((self.rd / "retro" / "task.md").read_text().count(vaultsync.SECTION_MARK), 1)

    def test_with_section_is_idempotent(self):
        self.install(version="v2", guardrails=GUARD)
        vaultsync.prepare(RUN)
        merged = vaultsync.with_section(self.rd, "# Retro task\n")
        self.assertIn(vaultsync.SECTION_MARK, merged)
        self.assertEqual(vaultsync.with_section(self.rd, merged), merged)


if __name__ == "__main__":
    unittest.main()
