"""Read-only view of the task autonomy mode that agent-worktree keeps in its session state (no agent-worktree import)."""
from __future__ import annotations

import json
import os
import re

INTERACTIVE = "interactive"
AUTO = "auto"
FULL_AUTO = "full-auto"
MODES = (INTERACTIVE, AUTO, FULL_AUTO)
SID_RE = re.compile(r"^[A-Za-z0-9._-]{1,200}$")


def state_dir(env=None) -> str:
    env = os.environ if env is None else env
    explicit = env.get("AGENT_WORKTREE_STATE_DIR")
    if explicit:
        return os.path.realpath(os.path.expanduser(explicit))
    base = env.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.realpath(os.path.join(os.path.expanduser(base), "agent-worktree"))


def root_session(env=None, session_id: str | None = None) -> str | None:
    env = os.environ if env is None else env
    return env.get("HERDR_ROOT_SESSION_ID") or session_id or env.get("CLAUDE_CODE_SESSION_ID") or None


def _valid(sid) -> bool:
    return isinstance(sid, str) and bool(SID_RE.match(sid)) and sid not in (".", "..")


def current(env=None, session_id: str | None = None) -> str:
    sid = root_session(env, session_id)
    if not _valid(sid):
        return INTERACTIVE
    try:
        with open(os.path.join(state_dir(env), "sessions", sid + ".json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return INTERACTIVE
    if not isinstance(st, dict) or st.get("status") != "active" or not isinstance(st.get("repos"), list):
        return INTERACTIVE
    mode = st.get("autonomy")
    return mode if mode in MODES else INTERACTIVE


def is_auto(mode) -> bool:
    return mode in (AUTO, FULL_AUTO)
