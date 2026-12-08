#!/usr/bin/env python3
"""The kit's own tickets: GitHub Issues in the kit's tickets repository on the Project "Chuang Platform Kit", its ids
in config/board.json (chuang-platform-kit-tickets#207: the kit's board brought to everything its host's does).

Every rule, every board write and every command is chuang_sdlc.tenant_tool's, the one copy every tenant board runs;
this file is the kit's wiring and nothing else. A commit names its ticket in a `Ticket: #N` trailer (several:
`Ticket: #12, #14`), checked by git's commit-msg hook (scripts/git-hooks/commit-msg), or says `Ticket: none (why)`
when no work item owns it.

    python scripts/tickets.py start N [N ...]         a session picks them up: the Shipyard, Building
    python scripts/tickets.py status STATUS #N [...] [--back]
    python scripts/tickets.py eta N <when | none>     light N needs --ask "..." | clear     triage N[,N] P1..P4
    python scripts/tickets.py done #N [...] [--release SHA] [--note TEXT]
    python scripts/tickets.py check MSGFILE           the commit-msg hook
    python scripts/tickets.py loe-actual #N [...]     the hook's detached run: one ticket.committed for the autopilot
    python scripts/tickets.py new KIND "Title" --area AREA --priority P1-P4 --loe 2h --reuse "..." --body-file PATH
    python scripts/tickets.py labels

The board's autopilot (the push decider, the record store, the bus) is named in config/board.json `autopilot`; the
tool reaches it with the developer's own Google sign-in. It runs on the checkout's own chuang_sdlc and kit, never an
installed copy, so a change to either is the one the hook runs.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))
BOARD = os.path.join(ROOT, 'config', 'board.json')

from chuang_sdlc import tenant_tool  # noqa: E402

_CONFIG = {}


def config() -> dict:
    """The board's config (config/board.json), read once a process."""
    if not _CONFIG:
        with open(BOARD, encoding='utf-8') as f:
            _CONFIG.update(json.load(f))
    return _CONFIG


def tool() -> tenant_tool.Tool:
    """The kit's tool: its tenant key, host project and topic from the config's `autopilot`, its captain the owner,
    Platform the default Area, and a `Session:` line git can read asked of every commit."""
    auto = config().get('autopilot') or {}
    return tenant_tool.Tool(config=config, tenant=auto['tenant'], host_project=auto['project'],
                            topic=auto.get('topic') or 'desktop-tasks',
                            owner=(config().get('people') or {}).get('captain') or 'Snow White', script=__file__,
                            default_area='Platform', session_rule=True, usage=__doc__).install()


if __name__ == '__main__':
    sys.exit(tool().main())
