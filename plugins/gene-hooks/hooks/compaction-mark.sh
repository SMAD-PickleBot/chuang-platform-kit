#!/usr/bin/env bash
# SessionStart: mark a session that was compacted or resumed. Its context re-states skills from before, at the version
# it loaded then, and Claude Code says nothing of a newer installed copy, so the session's next prompt checks them
# (session-fresh.lib.sh, stale-skills.py; 1.28.0, SMADPickleBot #1665). Says nothing itself; every exit is 0.
# Inside plugin-version.sh until 1.52.0 (chuang-platform-kit-tickets #242), when that hook's own job, saying that a
# plugin is behind, was retired: Claude Code updates a plugin by itself soon after a session starts.
input=$(cat 2>/dev/null)
fresh_re='"source" *: *"(compact|resume)"'
sid_re='"session_id" *: *"([A-Za-z0-9_-]+)"'
if [[ "$input" =~ $fresh_re ]] && [[ "$input" =~ $sid_re ]]; then
  fresh_state="${CLAUDE_SESSION_FRESH_STATE:-$HOME/.claude/session-fresh}"
  mkdir -p "$fresh_state" 2>/dev/null && : >"$fresh_state/stale-${BASH_REMATCH[1]}.mark" 2>/dev/null
fi
exit 0
