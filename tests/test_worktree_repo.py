"""Linked worktrees: main_root, repo config fallback to the main checkout, and linked deps staying out of the diff."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "wp1"))

from wp1helpers import EnvCase, git, write  # noqa: E402

from vlooplib import config, gitsnap, paths, state  # noqa: E402


class WorktreeRepoTest(EnvCase):
    def setUp(self):
        super().setUp()
        self.main = self.make_repo("proj", files={"src/a.js": "a\n", ".gitignore": "node_modules/\n"})
        self.wt = self.tmp / "proj" / ".worktrees" / "t1"
        write(self.main / ".git" / "info" / "exclude", "/.worktrees/\n")
        git(self.main, "worktree", "add", "-q", "-b", "task/t1", str(self.wt))
        self.wt = Path(os.path.realpath(self.wt))

    def test_main_root_for_main_and_linked(self):
        self.assertEqual(gitsnap.repo_for(self.main)["main_root"], str(self.main))
        sub = gitsnap.repo_for(self.wt / "src")
        self.assertEqual(sub["root"], str(self.wt))
        self.assertEqual(sub["main_root"], str(self.main))
        self.assertEqual(sub["slug"], "t1")
        self.assertNotEqual(sub["key"], gitsnap.repo_for(self.main)["key"])

    def test_main_root_follows_main_when_worktree_is_outside(self):
        outside = self.tmp / "elsewhere"
        git(self.main, "worktree", "add", "-q", "-b", "task/t2", str(outside))
        self.assertEqual(gitsnap.repo_for(outside)["main_root"], str(self.main))

    def test_main_root_falls_back_to_common_dir_parent(self):
        with mock.patch.object(gitsnap, "_git", return_value=(1, "", "boom")):
            linked_git_dir = str(self.main / ".git" / "worktrees" / "t1")
            self.assertEqual(gitsnap._main_root(str(self.wt), linked_git_dir, str(self.main / ".git")), str(self.main))
            self.assertEqual(gitsnap._main_root(str(self.wt), linked_git_dir, str(self.tmp / "bare.git")),
                             str(self.wt))

    def test_local_config_only_in_main_applies_in_worktree(self):
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "from main", "enabled": True}))
        self.assertEqual(config.repo_config(self.wt).get("notes"), "from main")
        self.assertEqual(config.load(self.wt).get("notes"), "from main")
        self.assertEqual(paths.repo_config_paths(self.wt)[0], self.main / ".agent-verify-loop.local.json")
        self.assertEqual(config.repo_config_files(self.wt), [])
        self.assertIn("main checkout", config.repo_config_label(self.wt))

    def test_brief_config_text_mentions_main_checkout_config(self):
        from vlooplib import prompts
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "from main"}))
        text = prompts._repo_config_text(str(self.wt))
        self.assertIn("from main checkout", text)
        self.assertIn(str(self.main), text)
        self.assertIn("from main", text)
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "plain"}))
        self.assertEqual(json.loads(prompts._repo_config_text(str(self.main)))["notes"], "plain")
        self.assertEqual(prompts._repo_config_text(str(self.tmp)), "")

    def test_worktree_config_wins_over_main(self):
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "main"}))
        write(self.wt / ".agent-verify-loop.local.json", json.dumps({"notes": "worktree"}))
        self.assertEqual(config.repo_config(self.wt).get("notes"), "worktree")
        self.assertEqual(config.repo_config_files(self.wt), [self.wt / ".agent-verify-loop.local.json"])

    def test_shared_config_falls_back_to_main_per_file(self):
        write(self.main / ".agent-verify-loop.json", json.dumps({"notes": "shared", "enabled": False}))
        write(self.wt / ".agent-verify-loop.local.json", json.dumps({"notes": "local"}))
        cfg = config.repo_config(self.wt)
        self.assertEqual(cfg["notes"], "local")
        self.assertIs(cfg["enabled"], False)
        self.assertFalse(config.repo_enabled(self.wt))

    def test_plain_repo_config_paths_unchanged(self):
        self.assertEqual(paths.repo_config_paths(self.main),
                         [self.main / ".agent-verify-loop.local.json", self.main / ".agent-verify-loop.json",
                          self.main / ".claude" / "verify.json"])
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "x"}))
        self.assertEqual(config.repo_config_files(self.main), [self.main / ".agent-verify-loop.local.json"])
        plain = self.tmp / "nogit"
        plain.mkdir()
        self.assertEqual(paths.repo_config_paths(plain)[0], plain / ".agent-verify-loop.local.json")

    def test_repo_state_records_and_backfills_main_root(self):
        repo = gitsnap.repo_for(self.wt)
        st = {"repos": {}}
        rs = state.repo_state(st, repo)
        self.assertEqual(rs["main_root"], str(self.main))
        old = {"repos": {repo["key"]: {"root": repo["root"], "slug": "t1", "common_dir": repo["common_dir"]}}}
        self.assertEqual(state.repo_from_state(old, repo["key"])["main_root"], str(self.main))
        state.repo_state(old, repo)
        self.assertEqual(old["repos"][repo["key"]]["main_root"], str(self.main))

    def test_status_json_reports_main_root(self):
        sid = "s-wt"
        repo = gitsnap.repo_for(self.wt)
        st = state.load_session(sid) or {"session_id": sid, "repos": {}}
        state.repo_state(st, repo)
        legacy = gitsnap.repo_for(self.main)
        st["repos"][legacy["key"]] = {"root": legacy["root"], "slug": legacy["slug"], "touched": []}
        with state.session_lock(sid):
            state.save_session(st)
        out = self.vloop("status", "--json", "--session", sid, "--repo", str(self.wt))
        self.assertEqual(out.returncode, 0, out.stderr)
        repos = json.loads(out.stdout)["repos"]
        self.assertEqual(list(repos), [repo["key"]])
        self.assertEqual(repos[repo["key"]]["main_root"], str(self.main))
        self.assertEqual(repos[repo["key"]]["loop"]["status"], "idle")
        full = json.loads(self.vloop("status", "--json", "--session", sid).stdout)["repos"]
        self.assertEqual(full[legacy["key"]]["main_root"], str(self.main))

    def make_submodule(self):
        src = self.make_repo("subsrc", files={"s.txt": "s\n"})
        git(self.main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(src), "sub")
        return Path(os.path.realpath(self.main / "sub"))

    def test_submodule_main_root_is_itself(self):
        sub = self.make_submodule()
        self.assertTrue((sub / ".git").is_file())
        repo = gitsnap.repo_for(sub)
        self.assertEqual(repo["root"], str(sub))
        self.assertEqual(repo["main_root"], str(sub))
        self.assertEqual(gitsnap.main_root_of(sub / "nested-missing"), str(sub))
        self.assertNotIn(".git/modules", repo["main_root"])

    def test_submodule_does_not_take_config_from_git_modules(self):
        sub = self.make_submodule()
        write(self.main / ".agent-verify-loop.local.json", json.dumps({"notes": "host"}))
        modules = self.main / ".git" / "modules" / "sub"
        write(modules / ".agent-verify-loop.local.json", json.dumps({"notes": "modules"}))
        self.assertEqual(paths.repo_config_paths(sub)[0], sub / ".agent-verify-loop.local.json")
        self.assertEqual(paths.repo_config_paths(sub)[1], sub / ".agent-verify-loop.json")
        self.assertEqual(config.repo_config_files(sub), [])
        self.assertIsNone(config.repo_config(sub).get("notes"))

    def test_separate_git_dir_repo_main_root_is_its_toplevel(self):
        work = self.tmp / "sepwork"
        gitdir = self.tmp / "sepgit"
        git(self.tmp, "init", "-q", "-b", "master", "--separate-git-dir", str(gitdir), str(work))
        self.assertTrue((work / ".git").is_file())
        repo = gitsnap.repo_for(work)
        self.assertEqual(repo["main_root"], os.path.realpath(work))

    def test_linked_node_modules_symlink_is_not_in_the_diff(self):
        write(self.main / "node_modules" / "pkg" / "index.js", "module.exports = 1\n")
        os.symlink(self.main / "node_modules", self.wt / "node_modules")
        exclude = Path(git(self.wt, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").strip())
        with open(exclude, "a", encoding="utf-8") as f:
            f.write("/node_modules\n")
        self.assertEqual(git(self.wt, "status", "--porcelain").strip(), "")
        repo = gitsnap.repo_for(self.wt)
        base = gitsnap.snapshot(repo, "s1")
        write(self.wt / "src" / "a.js", "a\nb\n")
        after = gitsnap.snapshot(repo, "s1")
        files = git(self.wt, "diff", "--name-only", base["tree"], after["tree"],
                    env={**os.environ, **gitsnap.git_env(repo)}).split()
        self.assertEqual(files, ["src/a.js"])
        tree = git(self.wt, "ls-tree", "-r", "--name-only", after["tree"],
                   env={**os.environ, **gitsnap.git_env(repo)}).split()
        self.assertFalse([f for f in tree if f.startswith("node_modules")])


if __name__ == "__main__":
    unittest.main()
