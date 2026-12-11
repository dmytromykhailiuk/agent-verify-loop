# Verify loop: autonomy modes

In an agent-worktree task in `auto`/`full-auto` (context `Autonomy: <mode>`, read by `vloop` too) ask only at
ESCALATE:

- `vloop` grants browser QA itself. A needed login that is missing, `expired` or `stale` (or `auth_missing`/
  `auth_expired` last attempt) prints `browser QA downgraded: no saved auth (autonomy)`; list the unverified checks.
- Fix all blocking findings plus cheap in-scope minor ones and suggestions; list the rest in the final answer.
- No `--max-failed 0` (limit `loop.autonomy_max_failed_attempts`, 5).
- A changed file outside the task goes under Out of scope as "not part of this change".
- ESCALATE: `auto` asks as in step 7; `full-auto` runs the printed `decide accept` line and reports the change
  UNVERIFIED with its unfixed findings.
- Stale Verify orchestrator (`full-auto`): re-launch it once, then
  `$VL skip --reason "full-auto: stale verify owner"`.
- Retro proposals: "Later", listed, never accepted.
