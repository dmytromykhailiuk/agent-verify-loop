"""`vloop sync-prep --run <id>`: the task file for the vault keeper's `sync` op after a verify-loop pass."""
from __future__ import annotations

import sys
from pathlib import Path

from . import config, util
from .integrations import vault

SYNCED = ("passed", "accepted")
SECTION_MARK = "## Vault sync"
STANDALONE_MARK = "standalone"
FIELDS = ("run", "repo_root", "project", "branch", "vault_cli", "ops", "diff", "brief", "judge", "covering",
          "guardrails")


class SyncError(Exception):
    pass


def _runs_dir() -> Path:
    return util.state_dir() / "runs"


def _last_attempt(rd: Path) -> int:
    nums = []
    for p in rd.glob("attempt-*"):
        try:
            nums.append(int(p.name.split("-", 1)[1]))
        except ValueError:
            pass
    return max(nums) if nums else 0


def sync_dir(rd: Path) -> Path:
    return rd / "vault-sync"


def standalone_issued(rd: Path) -> bool:
    return (sync_dir(rd) / STANDALONE_MARK).is_file()


def judge_summary(ctx: dict, judge: dict | None) -> str:
    j = judge or {}
    lines = [f"verdict: {j.get('verdict') or j.get('result') or 'unknown'}",
             f"run status: {ctx.get('status')}", ""]
    disputes = ctx.get("disputes") or {}
    waived = {w if isinstance(w, str) else (w or {}).get("id") for w in ctx.get("waived") or []}
    for f in j.get("findings") or []:
        if not isinstance(f, dict):
            continue
        fid = f.get("id")
        notes = []
        if f.get("blocking"):
            notes.append("blocking")
        if f.get("waived") or fid in waived:
            notes.append("waived by the user")
        if fid in disputes:
            d = disputes[fid]
            notes.append("disputed by the user: " + str((d.get("reason") if isinstance(d, dict) else d) or ""))
        if f.get("downgrade_reason"):
            notes.append(f"downgraded: {f['downgrade_reason']}")
        where = f"{f.get('file')}:{f.get('line')}" if f.get("file") and f.get("line") else (f.get("file") or "")
        lines.append(f"- {fid} [{f.get('severity')}·{f.get('category')}] {f.get('title')} {where}".rstrip()
                     + (f" ({'; '.join(notes)})" if notes else ""))
    notes_ = ctx.get("user_notes") or []
    if notes_:
        lines += ["", "User notes:"] + [f"- {n}" for n in notes_]
    return "\n".join(lines) + "\n"


def _skip_reason(ctx: dict, cfg: dict) -> str | None:
    if not (cfg.get("vault") or {}).get("sync_after_pass", True):
        return "disabled (vault.sync_after_pass is false)"
    if ctx.get("status") not in SYNCED:
        return f"run is {ctx.get('status')}, sync runs after a pass"
    found = vault.discover()
    if found is None:
        return "no agent-vault"
    if not vault.supports_guardrails():
        return f"agent-vault contract {found.contract or 1} (needs {vault.GUARDRAILS_CONTRACT}): update agent-vault"
    root = (ctx.get("repo") or {}).get("root")
    schema = vault.vault_schema(root) if root else None
    if schema is None:
        return "no vault for this repo"
    if schema < vault.GUARDRAILS_SCHEMA:
        return "vault needs migration: /vault migrate"
    return None


def task_text(fields: dict[str, str], changed: list[str]) -> str:
    body = "\n".join(f"{k}: {fields[k]}" for k in FIELDS)
    lines = "\n".join(f"  - {p}" for p in changed)
    return (f"# Vault sync task — run {fields['run']}\n\nOperation: sync\n\n"
            f"Follow the `ops` file below (after reading reference/schema.md). Read only the files named here.\n\n"
            f"{body}\nchanged:\n{lines or '  (none)'}\n")


def prepare(run_id: str) -> tuple[str | None, Path | None]:
    """(skip reason, task path). Writes run/<id>/vault-sync/ when the sync can run."""
    rd = _runs_dir() / run_id
    ctx = util.read_json(rd / "context.json")
    if not isinstance(ctx, dict):
        raise SyncError(f"run {run_id} not found")
    root = (ctx.get("repo") or {}).get("root") or ""
    cfg = config.load(root)
    reason = _skip_reason(ctx, cfg)
    if reason:
        return reason, None
    found = vault.discover()
    n = _last_attempt(rd)
    att = rd / f"attempt-{n}"
    summary = util.read_json(att / "diff.numstat.json", {}) or {}
    changed = [r["path"] for r in summary.get("rows") or [] if r.get("path")]
    source = list(summary.get("source_files") or changed)
    d = sync_dir(rd)
    d.mkdir(parents=True, exist_ok=True)
    judge_path = d / "judge.md"
    util.atomic_write_text(judge_path, judge_summary(ctx, util.read_json(att / "judge.json")))
    covering = vault.covering_notes(root, source) if source else []
    util.atomic_write_json(d / "covering.json", covering)
    guard = util.read_json(att / "guardrails.json") or vault.guardrails_json(root, source, 0) or {}
    util.atomic_write_json(d / "guardrails.json", guard)
    fields = {
        "run": run_id, "repo_root": root, "project": (ctx.get("repo") or {}).get("slug") or "",
        "branch": (ctx.get("repo") or {}).get("branch") or "", "vault_cli": str(found.cli),
        "ops": str(found.skill_dir / "ops" / "sync.md"), "diff": str(att / "diff.patch"),
        "brief": str(rd / "brief.md"), "judge": str(judge_path), "covering": str(d / "covering.json"),
        "guardrails": str(d / "guardrails.json"),
    }
    task = d / "task.md"
    util.atomic_write_text(task, task_text(fields, changed))
    return None, task


def with_section(rd: Path, text: str) -> str:
    """The retro task text plus the vault-sync task when `sync-prep` already wrote one for this run."""
    task = sync_dir(rd) / "task.md"
    if SECTION_MARK in text or not task.is_file() or standalone_issued(rd):
        return text
    body = task.read_text(encoding="utf-8").split("\n", 2)[2].lstrip("\n")
    return (text.rstrip("\n") + f"\n\n{SECTION_MARK} (do this in the same session, after the retro)\n\n"
            + body)


def prepare_for_retro(run_id: str) -> str | None:
    if standalone_issued(_runs_dir() / run_id):
        return None
    try:
        prepare(run_id)
    except SyncError:
        return None
    except Exception as exc:  # noqa: BLE001
        return f"sync: skipped ({type(exc).__name__}: {exc})".splitlines()[0]
    return None


def _retro_task_state(rd: Path) -> str | None:
    plan = util.read_json(rd / "retro" / "plan.json") or {}
    task = rd / "retro" / "task.md"
    if plan.get("policy") != "full" or not task.is_file():
        return None
    return "included" if SECTION_MARK in task.read_text(encoding="utf-8") else "missing"


def sync_prep(run_id: str) -> str:
    from . import metrics, transports

    rd = _runs_dir() / run_id
    if _retro_task_state(rd) == "included":
        return f"sync: already included in the retro task (one keeper) · task: {rd / 'retro' / 'task.md'}"
    reason, task = prepare(run_id)
    if reason:
        return f"sync: skipped ({reason})"
    util.atomic_write_text(sync_dir(rd) / STANDALONE_MARK, util.now_iso() + "\n")
    ctx = util.read_json(rd / "context.json") or {}
    cfg = config.load((ctx.get("repo") or {}).get("root"))
    nxt = metrics.retro_next(run_id, transports.select(cfg).name, ctx.get("platform"), task=task,
                             description="vault sync")
    return f"sync: vault sync ready · task: {task}\n{nxt}"


def cmd_sync_prep(args) -> int:
    try:
        print(sync_prep(args.run))
    except SyncError as e:
        print(f"vloop: error: {e}", file=sys.stderr)
        return 2
    return 0


def register(sub) -> None:
    p = sub.add_parser("sync-prep", help="vault sync task file after a verify-loop pass (agent-vault contract 2)")
    p.add_argument("--session", default=None, help="session id (default: the platform's session env)")
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_sync_prep)
