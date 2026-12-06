"""PreToolUse on the wrap-up: a reply button never says ship, deploy, release or push.

A reply button's label is sent as the user's own prompt when it is clicked, and a ship-word recorder (claude-shared's
release-words.py) takes a prompt that is just such a word, a "yes" in front included, as a release order. On
12/5/26 9:23 PM PT a button labeled "Yes, release it", the answer to "Release the Firestore rules change?", shipped
the whole dock that way (SMADPickleBot CO #2952; chuang-platform-kit-tickets#204). So a reply label (one with no
app `action`) that names one of those words is refused, with the word and what to write instead; a real ship
decision is the app's own action, never a reply.

Reads the PreToolUse event on stdin; exit 2 with the reason on stderr refuses, exit 0 lets the call through. Standard
library only.
"""
import json
import re
import sys

WORDS = re.compile(r"\b(?:ship(?:s|ped|ping)?|deploy(?:s|ed|ing)?|releas(?:e|es|ed|ing)|push(?:es|ed|ing)?)\b", re.I)


def refused(event: dict) -> str:
    """The refusal's words for a wrap-up whose reply button names a ship word, else ''."""
    name = event.get('tool_name') or ''
    if not name.endswith('wrap_up'):
        return ''
    actions = (event.get('tool_input') or {}).get('actions') or []
    if isinstance(actions, str):
        try:
            actions = json.loads(actions)
        except ValueError:
            return ''
    for a in actions if isinstance(actions, list) else []:
        if not isinstance(a, dict) or a.get('action'):
            continue   # an app action is the app's own button, never a prompt
        label = str(a.get('label') or '')
        m = WORDS.search(label)
        if m:
            return (f'button-words: the reply button "{label}" says "{m.group(0)}". A clicked label is sent as the '
                    "user's prompt, and a prompt with a ship word starts a release (12/5/26: \"Yes, release it\" "
                    'shipped the dock). Label it with the thing itself ("Yes, tighten rules", "Apply it"), or use '
                    'the app\'s own action for a real ship decision, then call again.')
    return ''


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    why = refused(event if isinstance(event, dict) else {})
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
