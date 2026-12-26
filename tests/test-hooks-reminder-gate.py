#!/usr/bin/env python3
"""hooks/reminder-gate.py (Gene, 10/27/26 4:04 PM PT). Standard library only; the positive case first."""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plugins', 'gene-hooks', 'hooks')
spec = importlib.util.spec_from_file_location('reminder_gate', os.path.join(HERE, 'reminder-gate.py'))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
FAILS = []


def check(label, got, want):
    print(('PASS  ' if got == want else 'FAIL  ') + label + ('' if got == want else f'\n        got  {got!r}\n        want {want!r}'))
    if got != want:
        FAILS.append(label)


def transcript(*texts):
    return [json.dumps({'type': 'user', 'message': {'content': 'hi'}})] + [
        json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': t}]}}) for t in texts]


def run(text, active=False):
    return G.decide({'transcript_path': 'x', 'stop_hook_active': active}, read=lambda p: transcript('working...', text))


bare = 'Still waiting on you: the ticket-start installer, `ship`, and the three open decisions.'
listed = ('Waiting on your two decisions:\n\n1. **The admin key:** delete it? On yes I remove it.\n'
          '2. **SMPDReport:** create a private repo? On yes I push it.')
check('the positive case: "the three open decisions" with nothing listed holds the turn and names the phrase',
      (run(bare).get('decision'), 'the three open decisions' in run(bare).get('reason', '') or 'Still waiting on you' in run(bare).get('reason', '')),
      ('block', True))
check('the same reminder with the items numbered goes through', run(listed), {})
check('the hold asks for one short follow-up, never the reply again (Gene, 11/5/26: a report arrived twice)',
      ('do NOT send it again' in run(bare).get('reason', ''), 'ONE short follow-up' in run(bare).get('reason', '')),
      (True, True))
check('each pointer phrase is caught; plain replies are not',
      ([bool(G.pointer(t)) for t in ('see above', 'the installer above', 'as listed earlier', 'your 2 questions',
                                      'still open for you')],
       [bool(G.pointer(t)) for t in ('The board shows three columns.', 'I fixed it above the fold', 'Two tests failed.')]),
      ([True] * 5, [False] * 3))
check('a second stop in the turn, an unreadable transcript, or no transcript lets go',
      (run(bare, active=True), G.decide({'transcript_path': 'nope'}, read=lambda p: (_ for _ in ()).throw(OSError())), G.decide({})),
      ({}, {}, {}))
check('only the final reply counts: a pointer in an earlier message of the turn does not hold it',
      G.decide({'transcript_path': 'x'}, read=lambda p: transcript(bare, 'All done; nothing waits on you.')), {})


def turn(text, *calls, ask=None, before=()):
    """A turn: the calls of an earlier one, a prompt, this turn's calls (a command or (tool, input)), then the reply."""
    def use(c):
        name, inp = c if isinstance(c, tuple) else ('Bash', {'command': c})
        return json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': inp}]}})
    calls = list(calls) + ([('mcp__ccd_turn__wrap_up', {'recap': 'r', 'ask': ask})] if ask else [])
    lines = [use(c) for c in before] + [json.dumps({'type': 'user', 'message': {'content': 'go'}})] + [use(c) for c in calls]
    lines.append(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}))
    return G.decide({'transcript_path': 'x'}, read=lambda p: lines)


ASK = '12/10/26 9:00 AM PT · ticket: #2670: built.\n\nShould #2670 show the photo first?\n\n— 12/10/26 9:00 AM PT · ticket: #2670'
PLAIN = '12/10/26 9:00 AM PT · ticket: #2670: built. Which color do you want?'
held = turn(ASK, 'git status').get('reason', '')
check('the positive case, 11/29/26: a question about #2670 in a turn that never read its comments is held, naming the read',
      ('#2670' in held, 'gh issue view 2670 --comments' in held, 'do NOT send it again' in held), (True, True, True))
check('each way of reading the thread lets it through: --comments, --json comments, the API, a loop over several',
      [turn(ASK, c) for c in ('gh issue view 2670 --comments', 'gh issue view 2670 --json body,comments',
                              'gh api repos/o/r/issues/2670/comments', 'for n in 2669 2670; do gh issue view $n --comments; done')],
      [{}] * 4)
check('another ticket read, a longer number, a comment written, or a read in an earlier turn is no read of it',
      [bool(turn(ASK, c)) for c in ('gh issue view 2671 --comments', 'gh issue view 26701 --comments', 'gh issue comment 2670 --body-file x')]
      + [bool(turn(ASK, before=['gh issue view 2670 --comments']))], [True] * 4)
check("a question that names no ticket is about the reply's stamp's", (bool(turn(PLAIN)), turn(PLAIN, 'gh issue view 2670 --comments')), (True, {}))
LINK = '[o/r#{0}](https://github.com/o/r/issues/{0})'
FULL = f'12/10/26 9:00 AM PT · ticket: {LINK.format(2670)}, {LINK.format(2671)}: built.\n\nWhich color do you want?'
check('a stamp naming its tickets by their full links (kit-tickets #244) is read, each of them, and so is a link on the question itself',
      (G.asked_about(FULL), G.asked_about(f'Should {LINK.format(8)} show it?'), G.asked_about('Should o/r#9 show it?'),
       bool(turn(FULL, 'gh issue view 2670 --comments'))), (['2670', '2671'], ['8'], ['9'], True))
check("the wrap-up box's question and AskUserQuestion's count as the reply's",
      [bool(turn('12/10/26 9:00 AM PT · ticket: #7: built.', ask='Build it?')),
       bool(turn('12/10/26 9:00 AM PT · ticket: #7: built.', ('AskUserQuestion', {'questions': [{'question': 'Which for #8?'}]})))], [True, True])
check('no question, no ticket, a quoted question, a question in code or a link with a query is let through',
      [turn(t) for t in ('#2670 is built.', '12/10/26 9:00 AM PT · ticket: none: ready?', '#2670: Gene asked "what is this?" and it is answered.',
                         '> why #2670?', 'Run `x --why?` on #2670.', 'See https://x.y/z?a=1 for #2670.')], [{}] * 6)

with tempfile.TemporaryDirectory() as d:
    big = os.path.join(d, 't.jsonl')
    with open(big, 'w', encoding='utf-8') as f:
        f.write('x' * 5000 + '\n' + '\n'.join(transcript('working...', bare)))
    was, G.TURN_BYTES = G.TURN_BYTES, 2000
    check("a transcript longer than TURN_BYTES is read from its end alone, and its last reply is still checked",
          (len(G._tail(big)[0]) < 5000, G.decide({'transcript_path': big}).get('decision')), (True, 'block'))
    G.TURN_BYTES = was

print(f'{len(FAILS)} failure(s)' + (':\n' + '\n'.join(f'  - {f}' for f in FAILS) if FAILS else ''))
sys.exit(1 if FAILS else 0)
