#!/usr/bin/env python3
"""Stop: a reply that reminds Gene of pending items must spell them out (Gene, 10/27/26 4:04 PM PT: "how do we codify
this, in a exit hook maybe, so that you are required to list out manual instructions or decision details whenever you
remind me of an item that first was listed way back up the feed?"; the claude-shared rule of 10/26/26 6:29 PM PT, "a
reminder of a manual task restates the whole of it", broken that afternoon by "the three open decisions" with none
listed).

The turn's final reply (what Gene reads) is checked for a phrase that points at pending items without saying them:
"the three decisions", "your two questions", "the installer above", "as listed earlier", "see above", "still waiting
on you". When one is there and the reply carries no numbered list of at least two items, the turn is held once
(decision: block) with what to do: restate each item in full, with its steps and where they go. A second stop in the
same turn (stop_hook_active) lets go, so it never loops. Anything unreadable lets the reply through.

Since 1.47.0 (chuang-platform-kit-tickets #201) a question about a ticket is checked too: on 11/29/26 a session asked
Gene, seven times, what a comment on the ticket already answered ("all sessions need to read the entire ticket including
all the comments, before acting"). A reply, or the question its wrap-up box shows, that asks something about ticket #N
(named on the question's line, else the reply's own stamp) is held once unless the turn read #N's comments: a call
naming the number and `comments`. It reads the turn's tool calls, never what the question means.
Standard library only; tests/test-hooks-reminder-gate.py.
"""
import importlib.util
import json
import os
import re
import sys

COUNT = r'(?:two|three|four|five|six|seven|eight|nine|ten|\d+)'
POINTERS = [
    re.compile(rf'\b(?:the|your|my|those|these)\s+{COUNT}\s+(?:open\s+|pending\s+|remaining\s+)?'
               rf'(?:decisions?|questions?|steps?|items?|answers?|things|actions?)\b', re.I),
    re.compile(r'\b(?:as|see|listed|shown|given|described)\s+(?:above|earlier|before)\b', re.I),
    re.compile(r'\b(?:the|that)\s+(?:installer|command|steps?|instructions?|decisions?)\s+(?:above|earlier|from before)\b', re.I),
    re.compile(r'\bstill\s+(?:waiting|open)\s+(?:on|for)\s+(?:you|your)\b', re.I),
]
NUMBERED = re.compile(r'^\s*(?:\*\*)?\d+[.)]\s+\S', re.M)
QUESTION = re.compile(r'\?(?=[)\]*_]*(?:\s|$))')
QUOTED = re.compile(r'`[^`\n]*`|"[^"\n]*"|“[^”\n]*”')   # code and someone's words are not the session's question
TICKET = re.compile(r'(?:(?<![\w&])|(?<![\w/.:-])[\w.-]+/[\w.-]+)#(\d+)\b')   # "#12", or its full name "owner/repo#12"
STAMP_TICKET = re.compile(r'·\s*ticket:\s*((?:\[[^\]\n]*\]\([^)\n]*\)|[^\n:\[])*)')
TURN_BYTES = 8_000_000   # the transcript's tail searched for the turn's reads


def pointer(text: str) -> str:
    """The first phrase in `text` that points at pending items, or ''."""
    for p in POINTERS:
        m = p.search(text or '')
        if m:
            return m.group(0)
    return ''


def spelled_out(text: str) -> bool:
    """Whether `text` carries a numbered list of at least two items."""
    return len(NUMBERED.findall(text or '')) >= 2


def final_reply(lines: list) -> str:
    """The text of the turn's last assistant message, from transcript JSONL lines (newest last)."""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') != 'assistant':
            continue
        content = (entry.get('message') or {}).get('content')
        texts = [c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text'] if isinstance(content, list) else []
        if any(t.strip() for t in texts):
            return '\n'.join(texts)
    return ''


def asked_about(text: str, boxes: list = ()) -> list:
    """The ticket numbers a question in `text`, or in the wrap-up's `boxes`, is about: those on the question's own
    line, else the reply's stamp's. [] when nothing is asked or no ticket is named."""
    stamped = [n for s in STAMP_TICKET.findall(text or '') for n in TICKET.findall(s)]
    out = []
    for line in [ln for ln in (text or '').splitlines() if not ln.lstrip().startswith('>')] + list(boxes):
        if QUESTION.search(QUOTED.sub('', line)):
            out += TICKET.findall(line) or stamped
    return list(dict.fromkeys(out))


def _evidence_gate():
    """evidence-gate.py beside this file: the one reader of a turn and its tool calls."""
    spec = importlib.util.spec_from_file_location('evidence_gate', os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                                'evidence-gate.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def boxes(uses: list) -> list:
    """The questions the turn's boxes put to Gene: its last wrap-up's `ask`, and every AskUserQuestion."""
    asks = [str(i.get('ask') or '') for n, i in uses if n.endswith('wrap_up')][-1:]
    return [a for a in asks if a] + [str(q.get('question') or '') for n, i in uses if n == 'AskUserQuestion'
                                     for q in i.get('questions') or [] if isinstance(q, dict)]


def read_comments(number: str, uses: list) -> bool:
    """Whether a tool call read ticket `number`'s comments: one naming both `comments` and the number (`gh issue view N
    --comments`, `--json comments`, the API's issues/N/comments, a loop over several)."""
    whole = re.compile(rf'(?<!\d){number}(?!\d)')
    return any('comments' in t and whole.search(t) for t in (json.dumps(i) for _, i in uses))


def unread_ticket(text: str, lines: list) -> str:
    """The hold's reason when the reply asks about a ticket whose comments the turn never read, else ''."""
    gate = _evidence_gate()
    uses = gate.tool_uses(gate.turn(lines))
    unread = [n for n in asked_about(text, boxes(uses)) if not read_comments(n, uses)]
    if not unread:
        return ''
    which = ', '.join(f'#{n}' for n in unread)
    return (f'reminder-gate: you asked Gene something about {which} and this turn never read its comments, where his answer '
            'may already be (chuang-platform-kit-tickets #201; Gene: "all sessions need to read the entire ticket including '
            f'all the comments, before acting"). Read each now (`gh issue view {unread[0]} --comments`, with `--repo` for another '
            'board). Your reply has already reached Gene: do NOT send it again. Then send ONE short line: the question '
            'withdrawn and what his comment says, or that the thread was read and the question stands.')


def _tail(path: str) -> list:
    """The transcript's last TURN_BYTES as lines. Never the whole file: a long session's was 2.4 GB on 12/10/26, 12 s to
    read against the hook's 5 s limit, so every check here had silently stopped for it."""
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - TURN_BYTES))
        return f.read().decode('utf-8', errors='replace').splitlines()


def decide(event: dict, read=None) -> dict:
    """The Stop hook's answer: {} to let the reply through, or a block with the reason."""
    if event.get('stop_hook_active'):
        return {}
    path = event.get('transcript_path') or ''
    try:
        lines = (read or _tail)(path) if path else []
    except OSError:
        return {}
    text = final_reply(lines)
    hit = pointer(text)
    if not hit or spelled_out(text):
        why = unread_ticket(text, lines)
        return {'decision': 'block', 'reason': why} if why else {}
    return {'decision': 'block', 'reason': (
        f'reminder-gate: your reply points at pending items ("{hit}") without listing them. Gene reads only this reply '
        '(claude-shared CLAUDE.md, Replies to Gene: a reminder of a manual task restates the whole of it; 10/27/26: never '
        'remind him of a step you are not ready to present). Your reply has already reached Gene: do NOT send it again '
        '(Gene, 11/5/26: a full rewrite arrives as a second copy). Send ONE short follow-up holding only the items, each '
        'a numbered entry: what it is, what you need from him, and the full steps with where each goes; or one line '
        'saying the reminder was not meant.')}


def main(stdin=sys.stdin, out=sys.stdout) -> int:
    try:
        event = json.load(stdin)
    except ValueError:
        return 0
    answer = decide(event)
    if answer:
        out.write(json.dumps(answer) + '\n')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:   # noqa: BLE001 - a hook blocks only on purpose (claude-shared CLAUDE.md, Hooks)
        sys.exit(0)
