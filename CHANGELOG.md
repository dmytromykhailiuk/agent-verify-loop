# Changelog

## 0.8.0 — 2026-12-25

- After `vloop spawn retro` (or `spawn-wait retro`) writes `retro/result.md`, vloop calls
  `herdr-agent render --title "Retro <run id>" --project <repo name> <path>` when that CLI is found, and prints an extra
  `html: <absolute path>` line. The dependency is optional: without the CLI, with a herdr-agents that has no `render`,
  or when no page is created within 20 s, the output is the same as before and the exit code does not change.

## 0.7.0 — 2026-12-22

- The documentation classification changes for every repo that uses vloop. Markdown that defines agent behaviour and
  text files that hold dependencies or build code are now verified: the new `docs_exclude_globs` (`agents/**`,
  `skills/**`, `prompts/**`, `.claude/agents/**`, `.claude/skills/**`, `.claude/prompts/**`, `requirements*.txt`,
  `requirements/**`, `constraints*.txt`, `CMakeLists.txt`) is never documentation, even when it matches `docs_globs`.
  Without another flag such a path counts as source.
- A renamed or copied file is documentation only when both the old and the new path are.
- `docs_exclude_globs` is a repo config key and, like the other `*_globs`, appends to the defaults. `CLAUDE.md`,
  `AGENTS.md`, `commands/**` and nested folders such as `plugins/*/agents/**` stay documentation unless the repo adds
  them.

## 0.6.0 — 2026-12-11

- Task autonomy modes. `vlooplib.autonomy.current()` reads the `autonomy` field (`interactive`, `auto`, `full-auto`)
  of the agent-worktree task state `<state dir>/sessions/<root session>.json` (root: `HERDR_ROOT_SESSION_ID`, then the
  given session, then `CLAUDE_CODE_SESSION_ID`; state dir: `AGENT_WORKTREE_STATE_DIR`, then
  `$XDG_STATE_HOME/agent-worktree`, then `~/.local/state/agent-worktree`). A missing file, broken JSON, an invalid
  session id, an unknown value or a task that is not `active` read as `interactive`. Nothing changes without a task.
- `begin` records the mode as `autonomy` in the run's `context.json` (`begin --rerun` refreshes it). In `auto` and
  `full-auto` the attempt limit is the new `loop.autonomy_max_failed_attempts` (5): an explicit `--max-failed 0` (and
  the Verify orchestrator's no-limit default) counts as not given, any other explicit value wins.
- Browser QA in an autonomy mode needs no consent question: `vloop` grants it (consent source `autonomy`;
  `qa_browser_consent: never` and a browser QA the user declined in an earlier attempt of the run still win; an
  earlier grant in the same run is reused with its source and attempt unchanged). When browser QA needs a login (triage `needs_login` or a configured
  `auth.login_url`) and none is saved, when the saved login is `expired` or `stale`, or when QA reported
  `auth_missing`/`auth_expired` in the previous attempt, the plan runs QA as `run` and notes
  `browser QA downgraded: no saved auth (autonomy)`.
- `full-auto`: the escalation report ends with `Autonomy full-auto: run vloop decide accept --run <id> --note
  "full-auto: attempt cap reached, change unverified"` (still at most 25 lines), and the Stop gate blocks an escalated
  loop with that instruction instead of waiting for the user, through the usual `gate.max_blocks_per_fp` counter. A
  stale Verify orchestrator gets "re-launch it once, then `vloop skip --reason "full-auto: stale verify owner"`"
  instead of "Ask the user". `auto` and `interactive` are unchanged. The escalation report and the Stop gate follow
  the mode recorded in the run's `context.json` (the live mode only for runs that recorded none), so a mode change
  or a finished task between `begin` and the escalation does not change what they say.
- The verify-loop skill gained `autonomy.md` (read when the context says `Autonomy: auto`/`full-auto`) and the verify-retro skill an Autonomy section (no consent question, fix choice, no
  `--max-failed 0`, escalation, out-of-scope files, login problems, retro proposals left as Later).

## 0.5.3 — 2026-12-06

- Linked git worktrees: the repo record now carries `main_root` (realpath of the first `git worktree list` entry,
  else the parent of a `.git` common dir). The repo key and slug are unchanged, and state written before this
  version, which has no `main_root`, is still read.
- A `.agent-verify-loop.local.json` or `.agent-verify-loop.json` missing from a linked worktree's root is read from
  `main_root`, so the personal config of the main checkout keeps applying; the brief's repo-config text lists it too, labelled
  as coming from the main checkout.
- `vloop status --json` returns `main_root` in every `repos` entry.

## 0.5.2 — 2026-11-30

- The stale-owner steps (Stop gate reason and `vloop status` `stale:` line) are now flat text: "Ask the user which
  to do: (1) restart the Verify orchestrator: … (2) continue it here: … (3) close it: …". Option 1 carries a runnable
  `herdr-agent` restart command (absolute CLI path or `$HERDR_AGENT`) and the others the full vloop CLI path.
- The "ignored" gate message and the escalation `Fail` messages print the full vloop CLI path instead of the bare
  `vloop`, so they can be copied and run from any shell. Gate decisions are unchanged.

## 0.5.1 — 2026-11-29

- A run owned by a Verify orchestrator whose agent is gone no longer keeps the main gate waiting until
  `gate.external_owner_ttl_min` expires. `begin` records the owner agent (`owner_agent: {id, dir}` from
  `HERDR_AGENT_ID`/`HERDR_AGENT_DIR`) in the run and the session loop; `begin --rerun`, `brief`/`spawn` and `judge`
  re-claim the run for a restarted orchestrator. When the agent's `meta.json` says `dead`, `closed` or `error`, the
  Stop gate treats the run as unowned and stale (event `gate_stale_owner`, the inflight wait is skipped too) and falls
  back to the normal warn/block path. A missing agent dir does not count as gone.
- The gate reason for a stale owned run names the gone agent and lists the exact ways out: restart the Verify
  orchestrator, continue the run here (`vloop begin --rerun …` after a judged FAIL/INCONCLUSIVE, else the
  brief/spawn/judge steps), or close it (`vloop decide accept|stop` after a judged FAIL, or `vloop skip`).
- `vloop status` shows a `stale:` line for an open owned run whose owner agent is gone or silent longer than
  `gate.external_owner_ttl_min`, with the same steps.

## 0.5.0 — 2026-11-28

- Verify orchestrator support (needs herdr-agents >= 0.2.0, INTEGRATION 3; with an older herdr-agents vloop warns and
  falls back to the Agent tool, and `--kind verifier` is not passed). In a Verify orchestrator tab vloop uses the root
  session (`--session`, `$VLOOP_SESSION`, `$HERDR_ROOT_SESSION_ID`, platform env), the Herdr transport also works at
  depth >= 1, and reviewer, QA and retro agents launch with `--kind verifier`.
- Loop owner: `begin` records `owner: verify-orchestrator`; the main gate does not block an owned open loop while the
  owner is active (`gate.external_owner_ttl_min`, default 1440) and skips the retro reminder for it.
- `vloop begin --max-failed N` (0 = no limit; default 0 for Verify orchestrator runs) and `--mockups DIR|FILE`
  (design references appended to `brief.md`, ux specialist on). `vloop decide accept --reason` is an alias of `--note`.
- Mockups reach reviewers, the ux agent and QA through the brief's `## Design references`: reviewers check UI code
  against them, QA compares the running UI at `browser` scope.
- Run contexts (`runs/<run>/context.json`) gain `caller_session_id`: the session that ran vloop (its platform
  session env, else the run's session). `session_id` stays the root in a Verify orchestrator tab; headless agents
  get `caller_session_id` as `VLOOP_PARENT_SESSION_ID`, so cost tools attribute them to the Verify orchestrator.
- Child processes of vloop no longer inherit `HERDR_AGENT_READ_ONLY` and `HERDR_AGENT_MAY_DELEGATE`.
- Without a Verify orchestrator nothing changes.

## 0.4.0 — 2026-11-21

- Vault guardrails in review (agent-vault contract 2): reviewer and specialist tasks carry the conventions, accepted
  ADRs and C-/P- architecture items for the changed paths. MUST / ADR / C-P violations block as `convention`
  findings (one guardrail `[[link]]` is proof; an ADR needs a quoted Decision sentence); SHOULD, proposed and
  inferred items stay suggestions. New optional `guardrail_ref` in the reviewer schema; findings that cite a should
  convention or a link missing from `attempt-N/guardrails.json` are downgraded. Triage keeps the review at standard
  or deeper when a MUST scope is touched.
- `vloop sync-prep --run <id>`: after a pass writes `vault-sync/task.md` for the keeper's `sync` op (facts updated
  directly; ADR/convention/SAD changes as proposals) and prints a `next:` line; merged into the retro task when the
  retro is full. Config `vault.guardrails_budget` (1800) and `vault.sync_after_pass` (true).
- `verify-retro --proposals` applies vault-internal proposals with `vault proposal accept` and handles `needs-rebase`
  through the vault's `proposal-rebase` op; `retro-plan` lists pending proposals by kind; `vloop doctor` shows the
  agent-vault contract and the vault schema.
- With agent-vault contract 1 nothing changes: no guardrails block, no sync-prep.

## 0.3.0 — 2026-11-15

- Smarter triage (sonnet/medium, up to 10 turns): picks the cheapest QA scope that still exercises the criteria,
  raises only the review tier on low confidence, and gets new inputs: security-sensitive files (`security_globs`),
  UI-spec hints, perf hints and a calibration line from the ledger (how often each QA scope, review tier and
  specialist found something in the project's last runs). Its output gains `specialists`
  (`security`/`perf`/`ux` with `run`, `reason`, `focus`, and `ui_spec` for UX); older triage results still load.
- Specialist reviewers `verify-security`, `verify-perf`, `verify-ux` (read-only, same guard as the reviewer). Security
  blocks only with evidence (category security/data, medium+ confidence, valid anchor, an input → sink → impact
  scenario, an `evidence_ref` to the untrusted entry point, inside the diff); perf and UX are advisory and never fail
  the loop. A reviewer finding that repeats a specialist finding is marked `duplicate_of` and does not block. The
  reviewer skips the part of its checklist a running specialist covers.
- Plan: precedence `begin --security|--perf|--ux on|off` > repo `specialists` (`auto|on|off`) > triage; UX on
  triage's word needs UI files and a UI spec that is not clear. Overrides go to the plan notes; the plan records each
  specialist's decision under `specialists`. Security uses `models.security.high_risk` (opus/medium) when triage
  rates the risk high. Re-runs only turn specialists on: failed → recheck, passed → delta, or carried forward when the
  delta touches nothing the specialist covers; first time on → full. A delta touching security files re-triages
  when security did not run. Runs begun before this version keep reviewer + QA only.
- `vloop spawn|spawn-wait|record|guard` accept `security`, `perf`, `ux`; standalone `--roles` accepts them too, and
  a standalone reviewer brings the specialists along. Hooks, guard, integrity check, Herdr and headless transports
  treat specialists like the reviewer.
- Metrics: per-role tokens and cost for the specialists, `specialists_ran` and per-specialist `found` in ledger rows,
  a specialists counter in `ledger --summary`, and new `triage_eval` notes (a specialist ran and found nothing; the
  reviewer found a security or performance blocker while that specialist was off; UX forced on despite a clear spec).

## 0.2.0 — 2026-11-15

- agent-cost integration (export contract 1): with `cost_source` `auto` (default) or `agent-cost`, USD, tokens and
  wall/active/waiting/idle time of the main session and the loop's agents come from `agent-cost export` (until the
  run's close; `waiting_ms` missing → 0; the run window takes all four times from agent-cost); triage keeps its
  `claude -p` numbers; any failure falls back to vloop's own accounting. Agents after the close (the retro) take
  their numbers from a second export without `--until`, per agent with the same fallback; after `vloop spawn retro`
  finishes, the run's ledger row and `metrics.json` are recomputed so they carry the retro's numbers. Each agent and the main session carry
  `cost_source`, metrics carry `cost_provider`, and the digest, ledger rows and `ledger --summary` show active,
  waiting and idle minutes; the retro policy keeps using active time. An export with non-numeric numbers falls back.
  `cost_source` is allowed in repo config. A transport-launched retro keeps role `retro` whatever agent-cost's
  purpose. `vloop doctor` reports agent-cost and its contract.
- Fix: an in-session `vault-keeper` counts as the retro only when it is this run's retro, not any vault-keeper in
  the window. Ledger `cost_usd` now includes `retro`. Agent `cost_source` is now the data origin; the former detail
  (`estimate`, `cost-state`, …) moved to `cost_basis`.
- Herdr integration: CLI lookup `VERIFY_HERDR_AGENT` → `HERDR_AGENT` → `PATH` → skill; `integration` number check with
  fallback to the Agent-tool transport; exit 7 (`api_error`) with hint and resume; `spawn-wait` re-sends a prompt that
  was never delivered; child edits are attributed to `HERDR_ROOT_SESSION_ID` (fallback `HERDR_PARENT_SESSION_ID`);
  relative vault dirs are excluded from edit tracking; the retro hint uses `herdr-agent run` inside Herdr at depth 0.

## 0.1.0

First standalone release of the verify loop, extracted from a hand-installed Claude Code setup.

- Packaging like agent-vault: Claude Code plugin (`.claude-plugin/`), Codex plugin (`.codex-plugin/`,
  `.agents/plugins/`), skills.sh-compatible `skills/`, plugin `hooks/hooks.json`, and `scripts/sync_agents.py` that
  writes the plugin agent copies without the keys Claude plugin agents ignore (`hooks`, `mcpServers`, `permissionMode`).
- Skills `verify-loop`, `verify-review`, `verify-qa`, `verify-retro` (the old `/retro`), agent-neutral for Claude Code
  and Codex, with a Launch section (Agent tool, Codex custom agent, headless lines, generic sub-agent fallback).
- Agents `verify-triage`, `verify-reviewer`, `verify-qa` with `{{SKILL_DIR}}` placeholders that `vloop setup` fills in;
  Codex gets TOML agents.
- Platforms: Claude Code and Codex (hook payload normalization, `apply_patch` edit paths, `codex exec` triage and
  headless verifiers, Claude and Codex transcripts for metrics).
- Hooks: SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Stop, SubagentStart, SubagentStop; the reviewer/QA
  guard routes by agent type; a worktree integrity check backs it up where the guard cannot see every call.
- Transports: `agent`, `headless`, and a Herdr extension, selected by `transport` (default `auto`); third-party
  transports via `transport_modules` / `VLOOP_TRANSPORTS` (docs/transports.md).
- `vloop setup | uninstall | doctor`, `--install-browser` for the optional Playwright toolbox.
- Optional agent-vault integration through contract version 1 (`version --json`); everything works without it.
- Gate mode defaults to `warn`. Codex metrics count tokens and time; USD only for models in `config/pricing.json`.
- Docs: README, docs/transports.md, docs/templates.md. CI: Python 3.10–3.13 on Ubuntu and macOS.
