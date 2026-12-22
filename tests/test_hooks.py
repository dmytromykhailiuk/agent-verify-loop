"""WP1 hooks (§2.11): tracking, baselines, the Stop gate — cases (a)–(s) of the WP1 acceptance list."""
from __future__ import annotations

import json
import os
import sys
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "wp1"))

from wp1helpers import FIXTURES, EnvCase, git, write  # noqa: E402

from vlooplib import hooks, util  # noqa: E402

ENFORCE = {"VERIFY_LOOP_MODE": "enforce"}


class HookCase(EnvCase):
    def setUp(self):
        super().setUp()
        self.root = self.make_repo(files={"a.js": "a\n", "b.js": "b\n", "README.md": "# r\n", ".gitignore": "dist/\n"})
        self.slug = util.slugify(self.root.name)

    def rs(self, sid="s1"):
        st = self.session(sid)
        return next(iter(st["repos"].values())) if st and st["repos"] else None

    def set_loop(self, sid="s1", **kv):
        p = self.state / "sessions" / f"{sid}.json"
        st = json.loads(p.read_text())
        next(iter(st["repos"].values()))["loop"].update(kv)
        p.write_text(json.dumps(st))

    def stop(self, sid="s1", env=None, **extra):
        return self.hook_json("stop", self.p_stop(sid, self.root, **extra), env=env)


class TrackingTest(HookCase):
    def test_a_stop_without_state(self):
        self.assertEqual(self.hook("stop", self.p_stop("none", self.root), env=ENFORCE).stdout, "")
        self.assertIsNone(self.session("none"))

    def test_b_prompt_creates_state_and_baseline(self):
        self.hook("prompt", self.p_prompt("s1", self.root, "add b()"), env={"CLAUDE_CODE_ENTRYPOINT": "cli"})
        st = self.session("s1")
        self.assertEqual(st["task"]["prompts"][0]["text"], "add b()")
        self.assertEqual(st["entrypoint"], "cli")
        self.assertEqual(st["depth"], 0)
        rs = self.rs()
        self.assertEqual(rs["baseline"]["kind"], "snapshot")
        self.assertEqual(rs["baseline"]["trigger"], "prompt")
        self.assertEqual(rs["root"], str(self.root))
        self.assertEqual(self.event_names("s1"), ["prompt", "baseline"])
        # skill invocations are not recorded as task prompts; prompts are capped at 10
        self.hook("prompt", self.p_prompt("s1", self.root, "/verify-loop"))
        self.hook("prompt", self.p_prompt("s1", self.root, "/retro --full"))
        for i in range(12):
            self.hook("prompt", self.p_prompt("s1", self.root, f"p{i}" + "x" * 5000))
        prompts = self.session("s1")["task"]["prompts"]
        self.assertEqual(len(prompts), 10)
        self.assertTrue(prompts[-1]["text"].startswith("p11"))
        self.assertEqual(len(prompts[-1]["text"]), 4000)

    def test_c_pre_tool_snapshots_once_and_bash_fast_path(self):
        f = self.root / "a.js"
        self.hook("pre-tool", self.p_edit("s1", self.root, f, event="PreToolUse"))
        self.hook("pre-tool", self.p_edit("s1", self.root, f, event="PreToolUse"))
        self.assertEqual(self.event_names("s1"), ["baseline"])
        self.assertEqual(self.rs()["baseline"]["trigger"], "pre-edit")
        bash = {"session_id": "s2", "cwd": str(self.root), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": "echo hi > a.js"}}
        self.assertEqual(self.hook("pre-tool", bash).stdout, "")
        self.assertIsNone(self.session("s2"))
        self.assertEqual(self.event_names("s2"), [])

    def test_h_child_touch_lands_in_parent(self):
        self.hook("prompt", self.p_prompt("parent", self.root))
        child_env = {"HERDR_AGENT_DEPTH": "1", "HERDR_PARENT_SESSION_ID": "parent"}
        self.edit("child", self.root, "a.js", env=child_env)
        rs = self.rs("parent")
        self.assertEqual(rs["touched"], ["a.js"])
        self.assertEqual(rs["touch_sources"]["child"], 1)
        touch = [e for e in self.events("parent") if e["event"] == "touch"][0]
        self.assertEqual(touch["data"]["source"], "child")
        self.assertEqual(touch["data"]["child_session"], "child")
        self.assertIsNone(self.session("child"))
        self.assertIsNone(self.stop("child", env={**child_env, **ENFORCE}))
        # parent with no state yet: minimal parent state is created
        self.edit("child2", self.root, "b.js", env={"HERDR_AGENT_DEPTH": "1", "HERDR_PARENT_SESSION_ID": "p2"})
        self.assertEqual(self.rs("p2")["touched"], ["b.js"])
        self.assertEqual(self.rs("p2")["baseline"]["trigger"], "pre-edit")

    def test_h2_depth2_touch_lands_in_root(self):
        self.hook("prompt", self.p_prompt("root", self.root))
        env = {"HERDR_AGENT_DEPTH": "2", "HERDR_PARENT_SESSION_ID": "mid", "HERDR_ROOT_SESSION_ID": "root"}
        self.edit("grandchild", self.root, "a.js", env=env)
        self.assertEqual(self.rs("root")["touched"], ["a.js"])
        self.assertIsNone(self.session("mid"))
        self.assertIsNone(self.session("grandchild"))
        self.assertEqual(self.session("root")["task"]["n"], 1)

    def test_i_verify_agents_untracked(self):
        for agent in ("verify-qa", "verify-reviewer", "vault-keeper", "agent-verify-loop:verify-reviewer",
                      "agent-verify-loop:verify-qa", "agent-vault:vault-keeper", "verify-triage"):
            self.hook("post-tool", self.p_edit("s1", self.root, self.root / "a.js", agent_type=agent))
        self.assertIsNone(self.session("s1"))

    def test_l_excluded_paths(self):
        # vault root (template parent) is excluded even with VERIFY_LOOP_ALLOW_TMP=1
        vault = self.tmp / "vault" / "proj"
        vault.mkdir(parents=True)
        git(vault, "init", "-q", "-b", "master")
        write(vault / "note.md", "x")
        self.hook("post-tool", self.p_edit("s1", vault, vault / "note.md"))
        # a repo with _meta.json {"schema": …} is a vault repo
        meta = self.make_repo("metarepo", {"_meta.json": '{"schema": 1}', "n.md": "x"})
        self.hook("post-tool", self.p_edit("s1", meta, meta / "n.md"))
        # the Claude and Codex homes
        self.hook("post-tool", self.p_edit("s1", self.root, Path(os.environ["CLAUDE_CONFIG_DIR"]) / "skills" / "x.md"))
        self.hook("post-tool", self.p_edit("s1", self.root, Path(os.environ["CODEX_HOME"]) / "skills" / "x.md"))
        # not in a git work tree
        write(self.tmp / "loose" / "x.js", "x")
        self.hook("post-tool", self.p_edit("s1", self.tmp / "loose", self.tmp / "loose" / "x.js"))
        # disabled repo
        off = self.make_repo("offrepo", {"x.js": "x", ".claude/verify.json": '{"enabled": false}'})
        self.hook("post-tool", self.p_edit("s1", off, off / "x.js"))
        self.assertIsNone(self.session("s1"))
        # tmp is excluded without VERIFY_LOOP_ALLOW_TMP
        self.hook("post-tool", self.p_edit("s1", self.root, self.root / "a.js"), env={"VERIFY_LOOP_ALLOW_TMP": None})
        self.assertIsNone(self.session("s1"))
        self.hook("post-tool", self.p_edit("s1", self.root, self.root / "a.js"))
        self.assertEqual(self.rs()["touched"], ["a.js"])
        self.assertEqual(self.errors(), "")

    def test_m_bash_edit_diff(self):
        payload = json.loads((FIXTURES / "bash_edit_diff.json").read_text()
                             .replace("SID", "s1").replace("CWD", str(self.root))
                             .replace("FILE", str(self.root / "b.js")))
        write(self.root / "b.js", "b changed\n")
        self.hook("post-tool", payload)
        rs = self.rs()
        self.assertEqual(rs["touched"], ["b.js"])
        self.assertEqual(rs["touch_sources"]["bash"], 1)
        self.assertEqual(rs["baseline"]["kind"], "head-fallback")
        self.assertEqual(rs["baseline"]["trigger"], "post-bash")
        # files[] fallback when changedFiles is absent
        del payload["tool_response"]["bashEditDiff"]["changedFiles"]
        payload["tool_response"]["bashEditDiff"]["files"] = [{"filePath": str(self.root / "a.js")}]
        self.hook("post-tool", payload)
        self.assertEqual(self.rs()["touched"], ["a.js", "b.js"])
        # without bashEditDiff → nothing
        del payload["tool_response"]["bashEditDiff"]
        payload["session_id"] = "s2"
        self.hook("post-tool", payload)
        self.assertIsNone(self.session("s2"))

    def test_r_malformed_stdin(self):
        p = self.vloop("hook", "post-tool", stdin="{not json")
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertIn("hook.post-tool", self.errors())
        p = self.vloop("hook", "stop", stdin="[1, 2]")
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_s_gitignored(self):
        write(self.root / "dist" / "x.js", "x")
        self.hook("post-tool", self.p_edit("s1", self.root, self.root / "dist" / "x.js"))
        self.assertIsNone(self.session("s1"))

    def test_symlink_ignored(self):
        os.symlink(self.root / "a.js", self.root / "link.js")
        self.hook("post-tool", self.p_edit("s1", self.root, self.root / "link.js"))
        self.assertIsNone(self.session("s1"))

    def test_mode_off_env_and_debug_payloads(self):
        self.hook("prompt", self.p_prompt("s1", self.root), env={"VERIFY_LOOP_MODE": "off"})
        self.assertIsNone(self.session("s1"))
        self.hook("prompt", self.p_prompt("s1", self.root), env={"VERIFY_LOOP_DEBUG_PAYLOADS": "1"})
        files = list((self.state / "debug").glob("prompt-*.json"))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text())["prompt"], "do the thing")

    def test_injected_prompts_are_not_user_prompts(self):
        # subagent hand-backs arrive as UserPromptSubmit (WP7 bug #3): no task prompt, no new task after closure
        self.hook("prompt", self.p_prompt("s1", self.root, "fix it"))
        self.edit("s1", self.root, "a.js")
        p = self.vloop("skip", "--reason", "user said so", env={"CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        tree1 = self.rs()["baseline"]["tree"]
        for text in ('<agent-message from="ad21">\n[Subagent hand-back] report', "<task-notification>\ndone",
                     "  <system-reminder>x</system-reminder>"):
            self.hook("prompt", self.p_prompt("s1", self.root, text))
        st = self.session("s1")
        self.assertEqual((st["task"]["n"], st["task"]["prompts"]), (2, []))
        self.assertEqual(self.rs()["baseline"]["tree"], tree1)
        self.assertIsNotNone(self.rs()["closed_fp"])
        self.assertEqual([e["data"].get("injected") for e in self.events("s1") if e["event"] == "prompt"][-3:],
                         [True] * 3)
        self.hook("prompt", self.p_prompt("s1", self.root, "<b>bold</b> is a real prompt"))
        st = self.session("s1")
        self.assertEqual([p["text"] for p in st["task"]["prompts"]], ["<b>bold</b> is a real prompt"])
        self.assertIsNone(self.rs()["closed_fp"])

    def test_rebaseline_on_prompt_after_closure(self):
        self.hook("prompt", self.p_prompt("s1", self.root))
        self.edit("s1", self.root, "a.js")
        tree1 = self.rs()["baseline"]["tree"]
        p = self.vloop("skip", "--reason", "user said so", env={"CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.hook("prompt", self.p_prompt("s1", self.root, "next task"))
        rs = self.rs()
        self.assertEqual(rs["touched"], [])
        self.assertIsNone(rs["closed_fp"])
        self.assertNotEqual(rs["baseline"]["tree"], tree1)
        self.assertEqual(rs["loop"]["status"], "idle")
        st = self.session("s1")
        self.assertEqual(st["task"]["n"], 2)
        self.assertEqual([p["text"] for p in st["task"]["prompts"]], ["next task"])
        # pending changes keep the baseline
        self.edit("s1", self.root, "b.js")
        tree2 = self.rs()["baseline"]["tree"]
        self.hook("prompt", self.p_prompt("s1", self.root, "more"))
        self.assertEqual(self.rs()["baseline"]["tree"], tree2)
        self.assertEqual(self.rs()["touched"], ["b.js"])


class GateTest(HookCase):
    def touch(self, sid="s1", rel="a.js"):
        self.hook("prompt", self.p_prompt(sid, self.root))
        self.edit(sid, self.root, rel)

    def test_d_enforce_blocks_twice_then_ignored(self):
        self.touch()
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertTrue(out["reason"].startswith(
            f"verify-loop gate: this session changed code that hasn't been verified — {self.slug}: 1 files (a.js)."))
        self.assertIn('vloop skip --reason "<the user\'s words>"', out["reason"])
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block")
        out = self.stop(env=ENFORCE)
        self.assertNotIn("decision", out)
        self.assertEqual(out["systemMessage"],
                         f"⚠ verify-loop: unverified changes in {self.slug} (1 files); the gate stopped blocking after "
                         f"2 attempts. Run /verify-loop or {util.vloop_cli()} skip --reason \"…\".")
        names = self.event_names("s1")
        self.assertEqual(names.count("gate_block"), 2)
        self.assertEqual(names.count("gate_ignored"), 1)
        # a new change → new fingerprint → blocks again
        self.edit("s1", self.root, "a.js", text="more\n")
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block")

    def test_e_warn_once_per_fp(self):
        self.touch()
        out = self.stop()
        self.assertEqual(out, {"systemMessage": f"verify-loop (warn mode): unverified changes in {self.slug} (1 files) — "
                                                f"in enforce mode this stop would be blocked until /verify-loop runs."})
        self.assertIsNone(self.stop())
        self.edit("s1", self.root, "b.js")
        self.assertIn("warn mode", self.stop()["systemMessage"])
        self.assertEqual(self.event_names("s1").count("gate_warn"), 3)

    def test_f_question_defers(self):
        self.touch()
        self.assertIsNone(self.stop(env=ENFORCE, msg="Should I also update the docs?**"))
        self.assertEqual(self.events("s1")[-1]["event"], "gate_defer")
        self.assertEqual(self.events("s1")[-1]["data"]["reason"], "question")

    def test_g_defer_command(self):
        self.touch()
        p = self.vloop("defer", "--reason", "asked the user about scope", env={"CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertEqual(p.stdout.strip(), "verify-loop · deferred: asked the user about scope (gate passes once)")
        self.assertIsNone(self.stop(env=ENFORCE))
        self.assertEqual(self.events("s1")[-1]["data"]["reason"], "defer-cmd")
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block")

    def test_defer_cleared_by_new_touch(self):
        self.touch()
        self.vloop("defer", "--reason", "x", env={"CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertIsNotNone(self.rs()["gate"]["defer"])
        self.edit("s1", self.root, "b.js")
        self.assertIsNone(self.rs()["gate"]["defer"])
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block")

    def test_j_docs_only(self):
        self.touch(rel="README.md")
        out = self.stop(env=ENFORCE)
        self.assertEqual(out, {"systemMessage": "verify-loop · skipped: docs-only change (README.md)"})
        self.assertEqual(self.rs()["loop"]["status"], "skipped")
        self.assertIn("gate_skip_docs", self.event_names("s1"))
        self.assertIsNone(self.stop(env=ENFORCE))
        self.assertIsNone(self.stop(env=ENFORCE))

    def test_j_behaviour_markdown_blocks(self):
        self.touch(rel="agents/x.md")
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("agents/x.md", out["reason"])
        self.assertNotIn("gate_skip_docs", self.event_names("s1"))

    def test_k_reverted_edit(self):
        self.touch()
        write(self.root / "a.js", "a\n")
        self.assertIsNone(self.stop(env=ENFORCE))

    def test_n_background_inflight_escalated(self):
        self.touch()
        self.assertIsNone(self.stop(env=ENFORCE, background_tasks=[{"id": "b1", "status": "running"}]))
        self.assertEqual(self.events("s1")[-1]["data"]["reason"], "background")
        self.set_loop(inflight_since=util.now_iso(), status="open", run_id="r1", attempt=1)
        self.assertIsNone(self.stop(env=ENFORCE))
        self.assertEqual(self.events("s1")[-1]["data"]["reason"], "inflight")
        old = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 2 * 3600))
        self.set_loop(inflight_since=old, status="escalated")
        out = self.stop(env=ENFORCE)
        self.assertEqual(out, {"systemMessage": "verify-loop: escalated — waiting for your decision (/verify-loop status)"})
        # stale inflight + open loop without a judge → "started but not finished"
        self.set_loop(status="open", last_result=None)
        out = self.stop(env=ENFORCE)
        self.assertIn("run r1 was started but not finished", out["reason"])
        self.set_loop(status="open", last_result="fail")
        out = self.stop(env=ENFORCE)
        self.assertIn("run r1 is still open — attempt 1 was FAIL", out["reason"])

    def test_o_retro_block_once(self):
        self.touch()
        self.set_loop(run_id="r9", retro="pending", status="passed")
        write(self.root / "a.js", "a\n")  # nothing pending
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("vloop retro-plan --run r9", out["reason"])
        self.assertEqual(self.rs()["loop"]["retro"], "requested")
        self.assertIsNone(self.stop(env=ENFORCE))
        self.set_loop(run_id="r10", retro="pending")
        write(self.state / "runs" / "r10" / "retro" / "plan.json", "{}")
        self.assertIsNone(self.stop(env=ENFORCE))
        self.assertIsNone(self.stop())  # warn mode never asks for the retro

    def test_p_warn_reminder_daily(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        self.write_user_config(mode="warn", installed_at="2026-01-01", enforce_review_after=past)
        payload = {"session_id": "s1", "cwd": str(self.root), "hook_event_name": "SessionStart", "source": "startup"}
        out = self.hook_json("session-start", payload)
        self.assertIn("verify-loop: gate in warn mode since 2026-01-01", out["systemMessage"])
        self.assertIn("`vloop mode enforce`", out["systemMessage"])
        self.assertIsNone(self.hook_json("session-start", payload))
        self.assertEqual(self.event_names("s1"), ["session_start", "session_start"])
        (self.state / "reminder.stamp").unlink()
        future = (date.today() + timedelta(days=3)).isoformat()
        self.write_user_config(mode="warn", installed_at="2026-01-01", enforce_review_after=future)
        self.assertIsNone(self.hook_json("session-start", payload))

    def test_session_start_runs_gc_once_a_day(self):
        (self.state / "gc.stamp").unlink()
        old_run = self.state / "runs" / "old"
        write(old_run / "context.json", "{}")
        t = time.time() - 30 * 86400
        os.utime(old_run / "context.json", (t, t))
        os.utime(old_run, (t, t))
        self.hook("session-start", {"session_id": "s1", "cwd": str(self.root), "source": "startup"})
        self.assertEqual((self.state / "gc.stamp").read_text().strip(), util.today())
        for _ in range(50):
            if not old_run.exists():
                break
            time.sleep(0.05)
        self.assertFalse(old_run.exists())

    def test_q_non_cli_entrypoint(self):
        self.write_user_config(mode="enforce")
        self.touch()
        out = self.stop(env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertIn("warn mode", out["systemMessage"])
        out = self.stop(env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "VERIFY_LOOP_MODE": "enforce"})
        self.assertEqual(out["decision"], "block")
        self.assertEqual(self.stop(env={"CLAUDE_CODE_ENTRYPOINT": "cli"})["decision"], "block")

    def test_mode_off_stop(self):
        self.touch()
        self.write_user_config(mode="off")
        self.assertIsNone(self.stop())

    def test_multi_repo_reason(self):
        other = self.make_repo("other", {"x.py": "x\n"})
        self.touch()
        self.edit("s1", other, "x.py")
        out = self.stop(env=ENFORCE)
        self.assertIn(f"— {self.slug}: 1 files (a.js).", out["reason"])
        self.assertIn("— other: 1 files (x.py).", out["reason"])
        self.assertEqual(out["reason"].count("If the task is finished"), 1)


    def ago(self, seconds: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - seconds))

    def test_external_owner_waits_within_ttl(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso())
        self.assertIsNone(self.stop(env=ENFORCE))
        ev = self.events("s1")[-1]
        self.assertEqual((ev["event"], ev["data"]["reason"], ev["data"]["owner"]),
                         ("gate_wait", "external-owner", "verify-orchestrator"))
        self.set_loop(status="escalated")
        self.assertIsNone(self.stop(env=ENFORCE), "an escalated owned loop is the owner's question to ask")
        self.assertNotIn("gate_block", self.event_names("s1"))

    def test_external_owner_ttl_expired_blocks_with_owner_reason(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=self.ago(25 * 3600))
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("run r1 belongs to verify-orchestrator (its Herdr tab)", out["reason"])
        self.assertIn("gate.external_owner_ttl_min", out["reason"])
        self.assertIn("decide accept|stop --run r1", out["reason"])

    def test_external_owner_ttl_from_config(self):
        self.write_user_config(gate={"external_owner_ttl_min": 5})
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, owner="verify-orchestrator", owner_at=self.ago(600))
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block")
        self.set_loop(owner_at=self.ago(60))
        self.assertIsNone(self.stop(env=ENFORCE))
        self.write_user_config(gate={"external_owner_ttl_min": 0})
        self.set_loop(owner_at=self.ago(90 * 86400))
        self.assertIsNone(self.stop(env=ENFORCE), "ttl 0: the owner never expires")

    def test_closed_or_ownerless_loops_still_block(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner=None, owner_at=None)
        self.assertIn("run r1 is still open", self.stop(env=ENFORCE)["reason"])
        self.set_loop(status="accepted", owner="verify-orchestrator", owner_at=util.now_iso())
        self.assertEqual(self.stop(env=ENFORCE)["decision"], "block", "a closed loop has no owner to wait for")

    def test_owned_repo_waits_while_another_blocks(self):
        other = self.make_repo("other", {"x.py": "x\n"})
        self.touch()
        self.edit("s1", other, "x.py")
        p = self.state / "sessions" / "s1.json"
        st = json.loads(p.read_text())
        for rs in st["repos"].values():
            if rs["root"] == str(self.root):
                rs["loop"].update(status="open", run_id="r1", attempt=1, owner="verify-orchestrator",
                                  owner_at=util.now_iso())
        p.write_text(json.dumps(st))
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("— other: 1 files (x.py).", out["reason"])
        self.assertNotIn(self.slug + ":", out["reason"])

    def test_owned_loop_skips_the_retro_block(self):
        self.touch()
        self.set_loop(run_id="r9", retro="pending", status="passed", owner="verify-orchestrator",
                      owner_at=util.now_iso())
        write(self.root / "a.js", "a\n")
        self.assertIsNone(self.stop(env=ENFORCE), "the Verify orchestrator runs the retro, not main")
        self.assertNotIn("retro_block", self.event_names("s1"))

    def owner_agent(self, status: str | None, aid: str = "verify-1") -> dict:
        d = self.tmp / "agents" / aid
        if status is not None:
            write(d / "meta.json", json.dumps({"id": aid, "status": status}))
        return {"id": aid, "dir": str(d)}

    def test_dead_owner_blocks_with_stale_reason(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result=None, owner="verify-orchestrator",
                      owner_at=util.now_iso(), inflight_since=util.now_iso(), owner_agent=self.owner_agent("dead"))
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("run r1 belongs to verify-orchestrator, but its agent verify-1 is gone (status dead)",
                      out["reason"])
        self.assertIn("this session's changes are still unverified", out["reason"])
        self.assertIn("(1) restart the Verify orchestrator: the main session runs `", out["reason"])
        self.assertIn("Continue vloop run r1 …", out["reason"])
        self.assertIn("then its brief/spawn/judge steps", out["reason"])
        self.assertIn("skip --reason", out["reason"])
        self.assertNotIn("decide accept|stop", out["reason"], "nothing judged yet: decide is not offered")
        names = self.event_names("s1")
        self.assertIn("gate_stale_owner", names)
        self.assertNotIn("gate_wait", names)

    def test_closed_owner_after_fail_offers_rerun_and_decide(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso(), owner_agent=self.owner_agent("closed"))
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("(status closed)", out["reason"])
        self.assertIn("begin --rerun --run r1 --fix-notes -", out["reason"])
        self.assertIn("decide accept|stop --run r1", out["reason"])

    def test_gone_owner_gate_reason_names_restart_and_vloop_path(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso(), owner_agent=self.owner_agent("dead"))
        reason = self.stop(env=ENFORCE)["reason"]
        self.assertIn("(1) restart the Verify orchestrator", reason)
        self.assertIn("run verify --agent herdr-agents:verify-orchestrator --kind verify --prompt", reason)
        self.assertIn(f"{util.vloop_cli()} begin --rerun --run r1 --fix-notes -", reason)
        self.assertIn(f"{util.vloop_cli()} skip --reason", reason)
        self.assertIn(f"{util.vloop_cli()} decide accept|stop --run r1", reason)

    def test_error_owner_warns_in_warn_mode(self):
        self.touch()
        self.set_loop(status="open", run_id="r1", attempt=1, owner="verify-orchestrator", owner_at=util.now_iso(),
                      owner_agent=self.owner_agent("error"))
        out = self.stop(env={"VERIFY_LOOP_MODE": "warn"})
        self.assertIn("unverified changes", out["systemMessage"])
        self.assertIn("gate_stale_owner", self.event_names("s1"))

    def test_live_or_unknown_owner_still_waits(self):
        self.touch()
        for status in ("working", "idle", "blocked", "done", "api_error", None):
            with self.subTest(status=status):
                self.set_loop(status="open", run_id="r1", attempt=1, owner="verify-orchestrator",
                              owner_at=util.now_iso(), owner_agent=self.owner_agent(status, f"a-{status}"))
                self.assertIsNone(self.stop(env=ENFORCE))
        self.set_loop(owner_agent={"id": "x", "dir": None})
        self.assertIsNone(self.stop(env=ENFORCE))
        self.assertNotIn("gate_stale_owner", self.event_names("s1"))
        self.assertNotIn("gate_block", self.event_names("s1"))


def _max_bracket_depth(text: str) -> int:
    depth = peak = 0
    for ch in text:
        if ch in "([{":
            depth += 1
            peak = max(peak, depth)
        elif ch in ")]}":
            depth -= 1
    return peak


class StaleOwnerStepsTest(unittest.TestCase):
    def steps(self, **loop):
        return hooks.stale_owner_steps({"run_id": "r9", **loop})

    def check_common(self, text):
        self.assertIn("(1) restart the Verify orchestrator: the main session runs `", text)
        self.assertIn("run verify --agent herdr-agents:verify-orchestrator --kind verify --prompt "
                      "\"Continue vloop run r9 …\"`", text)
        self.assertIn(f"(2) continue it here: `{util.vloop_cli()} status` shows where run r9 stopped", text)
        self.assertIn(f"(3) close it: `{util.vloop_cli()} skip --reason \"<the user's words>\"`", text)
        self.assertLessEqual(_max_bracket_depth(text), 1, text)

    def test_no_result_yet(self):
        text = self.steps(last_result=None)
        self.check_common(text)
        self.assertNotIn("--rerun", text)
        self.assertNotIn("decide", text)

    def test_inconclusive(self):
        text = self.steps(last_result="inconclusive")
        self.check_common(text)
        self.assertIn(f"`{util.vloop_cli()} begin --rerun --run r9 --fix-notes -` after "
                      f"`{util.vloop_cli()} findings --run r9`", text)
        self.assertNotIn("decide", text)

    def test_fail_adds_decide(self):
        text = self.steps(last_result="fail")
        self.check_common(text)
        self.assertIn(f"`{util.vloop_cli()} begin --rerun --run r9 --fix-notes -`", text)
        self.assertIn(f"(fail: also `{util.vloop_cli()} decide accept|stop --run r9 --reason …`)", text)

    def test_herdr_agent_resolved_path(self):
        with mock.patch("vlooplib.transports.herdr.herdr_agent", return_value="/opt/herdr agent/bin/herdr-agent"):
            text = self.steps(last_result=None)
        self.assertIn("runs `/opt/herdr agent/bin/herdr-agent run verify --agent", text)
        self.assertNotIn("$HERDR_AGENT", text)

    def test_herdr_agent_falls_back_to_env_name(self):
        with mock.patch("vlooplib.transports.herdr.herdr_agent", return_value=None):
            text = self.steps(last_result=None)
        self.assertIn("runs `$HERDR_AGENT run verify --agent", text)

    def test_herdr_agent_lookup_error_falls_back(self):
        with mock.patch("vlooplib.transports.herdr.herdr_agent", side_effect=OSError("boom")):
            text = self.steps(last_result=None)
        self.assertIn("runs `$HERDR_AGENT run verify --agent", text)

    def test_vloop_path_with_space_is_intact(self):
        with mock.patch.object(util, "vloop_cli", return_value="~/My Plugins/verify loop/bin/vloop"):
            text = self.steps(last_result="fail")
            ignored = hooks.ignored_msg({"repos": {"k": {"slug": "s", "touched": ["a"]}}}, ["k"], 2)
        self.assertIn("`~/My Plugins/verify loop/bin/vloop status`", text)
        self.assertIn("`~/My Plugins/verify loop/bin/vloop skip --reason", text)
        self.assertIn("or ~/My Plugins/verify loop/bin/vloop skip --reason", ignored)


class AutonomyGateTest(HookCase):
    """The Stop gate inside an agent-worktree task with an autonomy mode."""

    def setUp(self):
        super().setUp()
        self.wt = self.tmp / "wt-state"
        os.environ["AGENT_WORKTREE_STATE_DIR"] = str(self.wt)
        self.hook("prompt", self.p_prompt("s1", self.root))
        self.edit("s1", self.root, "a.js")

    def mode(self, m):
        helpers.write_task_autonomy(self.wt, "s1", m)

    def owner_agent(self, status: str) -> dict:
        d = self.tmp / "agents" / "verify-1"
        write(d / "meta.json", json.dumps({"id": "verify-1", "status": status}))
        return {"id": "verify-1", "dir": str(d)}

    def test_full_auto_escalated_blocks_with_accept_then_gives_up(self):
        self.mode("full-auto")
        self.set_loop(status="escalated", run_id="r1", attempt=5, last_result="fail")
        line = (f'Autonomy full-auto: run {util.vloop_cli()} decide accept --run r1 '
                f'--note "full-auto: attempt cap reached, change unverified"')
        for _ in range(2):
            out = self.stop(env=ENFORCE)
            self.assertEqual(out["decision"], "block")
            self.assertIn("run r1 is escalated and nobody will answer in full-auto.", out["reason"])
            self.assertIn(line, out["reason"])
            self.assertNotIn("ask the user", out["reason"].lower())
        out = self.stop(env=ENFORCE)
        self.assertNotIn("decision", out)
        self.assertIn("the gate stopped blocking after 2 attempts", out["systemMessage"])
        self.assertEqual(self.event_names("s1")[-3:], ["gate_block", "gate_block", "gate_ignored"])

    def test_auto_and_interactive_escalated_wait_for_the_user(self):
        for m in ("auto", "interactive", None):
            with self.subTest(mode=m):
                if m:
                    self.mode(m)
                self.set_loop(status="escalated", run_id="r1", attempt=5, last_result="fail")
                self.assertEqual(self.stop(env=ENFORCE),
                                 {"systemMessage": "verify-loop: escalated — waiting for your decision "
                                                   "(/verify-loop status)"})

    def record_run_mode(self, run_id, m):
        d = self.state / "runs" / run_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "context.json").write_text(json.dumps({"run_id": run_id, "session_id": "s1", "autonomy": m}))

    def test_escalated_gate_follows_the_mode_recorded_for_the_run(self):
        line = (f'Autonomy full-auto: run {util.vloop_cli()} decide accept --run r1 '
                f'--note "full-auto: attempt cap reached, change unverified"')
        for live in ("interactive", None):
            with self.subTest(recorded="full-auto", live=live):
                if live:
                    self.mode(live)
                else:
                    helpers.write_task_autonomy(self.wt, "s1", "full-auto", status="finished")
                self.record_run_mode("r1", "full-auto")
                self.set_loop(status="escalated", run_id="r1", attempt=5, last_result="fail")
                out = self.stop(env=ENFORCE)
                self.assertEqual(out.get("decision"), "block")
                self.assertIn(line, out["reason"])
        for recorded in ("interactive", "auto"):
            with self.subTest(recorded=recorded, live="full-auto"):
                self.mode("full-auto")
                self.record_run_mode("r1", recorded)
                self.set_loop(status="escalated", run_id="r1", attempt=5, last_result="fail")
                self.assertEqual(self.stop(env=ENFORCE),
                                 {"systemMessage": "verify-loop: escalated — waiting for your decision "
                                                   "(/verify-loop status)"})

    def test_stale_owner_gate_follows_the_mode_recorded_for_the_run(self):
        self.mode("interactive")
        self.record_run_mode("r1", "full-auto")
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso(), owner_agent=self.owner_agent("dead"))
        self.assert_full_auto_stale(self.stop(env=ENFORCE)["reason"])
        self.mode("full-auto")
        self.record_run_mode("r1", "interactive")
        reason = self.stop(env=ENFORCE)["reason"]
        self.assertIn("Ask the user which to do: (1) restart the Verify orchestrator", reason)
        self.assertNotIn("Autonomy full-auto", reason)

    def assert_full_auto_stale(self, reason):
        self.assertIn("Autonomy full-auto: re-launch the Verify orchestrator once (the main session runs `", reason)
        self.assertIn("run verify --agent herdr-agents:verify-orchestrator --kind verify", reason)
        self.assertIn(f'`{util.vloop_cli()} skip --reason "full-auto: stale verify owner"`', reason)
        self.assertNotIn("Ask the user", reason)

    def test_full_auto_gone_owner(self):
        self.mode("full-auto")
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso(), owner_agent=self.owner_agent("dead"))
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("its agent verify-1 is gone (status dead)", out["reason"])
        self.assert_full_auto_stale(out["reason"])

    def test_full_auto_silent_owner(self):
        self.mode("full-auto")
        old = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 3 * 86400))
        self.set_loop(status="open", run_id="r1", attempt=1, owner="verify-orchestrator", owner_at=old)
        out = self.stop(env=ENFORCE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("the owner has been silent longer than gate.external_owner_ttl_min", out["reason"])
        self.assert_full_auto_stale(out["reason"])

    def test_auto_gone_owner_still_asks(self):
        self.mode("auto")
        self.set_loop(status="open", run_id="r1", attempt=1, last_result="fail", owner="verify-orchestrator",
                      owner_at=util.now_iso(), owner_agent=self.owner_agent("dead"))
        reason = self.stop(env=ENFORCE)["reason"]
        self.assertIn("Ask the user which to do: (1) restart the Verify orchestrator", reason)
        self.assertNotIn("Autonomy full-auto", reason)


class IgnoredMsgTest(unittest.TestCase):
    def test_names_vloop_path(self):
        msg = hooks.ignored_msg({"repos": {"k": {"slug": "s", "touched": ["a"]}}}, ["k"], 2)
        self.assertIn(f"Run /verify-loop or {util.vloop_cli()} skip --reason", msg)


if __name__ == "__main__":
    unittest.main()
