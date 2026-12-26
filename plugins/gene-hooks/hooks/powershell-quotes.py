"""PreToolUse on PowerShell: a call that hands a native program (gcloud, gh, git, ...) a single-quoted argument or
here-string holding a double quote is refused, background or not: Windows PowerShell 5.1 passes it mangled. The reason
says to run it with the Bash tool. In foreground-guard.py from 1.9.0 to 1.50.0; its own hook since 1.51.0
(chuang-platform-kit-tickets #242), its rules unchanged.

Refused with exit 2, the reason on stderr. Anything unexpected exits 0: a broken hook must never trap a session.
Standard library only; tests/test-hooks-powershell-quotes.py.
"""
import json
import re
import sys

NATIVE = re.compile(r'(?:&\s*)?["\']?(?:[\w:/\\.-]*[/\\])?(gcloud|gh|git|docker|curl|node|npx|npm|python[0-9.]*|py|'
                    r'terraform|jq|ssh|gsutil|bq|az|kubectl|bash|wsl)(?:\.exe|\.cmd)?["\']?(?:\s|$)', re.I)
LITERAL = re.compile(r"@'\r?\n.*?\r?\n'@|'(?:[^']|'')*'", re.S)   # a single-quoted string or here-string


def mangled_quotes(cmd: str):
    """The program a PowerShell command hands a single-quoted argument holding a double quote, or None. Windows
    PowerShell 5.1 passes that argument with its inner double quotes unescaped, so the program reads them as its own
    quoting and strips them: a gcloud filter, a gh --jq program or a git commit message arrives mangled (Gene, 10/24/26
    10:03 AM PT, after "PowerShell strips the quotes inside the filter, so I'm running it from Git Bash instead" once
    too often: "fix it so we do the right thing in the first place"). `--%` (stop-parsing) is left alone."""
    if '--%' in cmd:
        return None
    for m in LITERAL.finditer(cmd):
        if '"' not in m.group(0):
            continue
        segment = re.split(r'[;|{(\n]', cmd[:m.start()])[-1].strip()   # the command the literal is an argument of
        native = NATIVE.match(re.sub(r'^\$[\w:]+\s*=\s*', '', segment))   # `$j = gcloud ...` runs gcloud too
        if native:
            return native.group(1)
    return None


def reason(event: dict):
    """The refusal's reason, or None to allow."""
    if event.get('tool_name') != 'PowerShell':
        return None
    exe = mangled_quotes(str((event.get('tool_input') or {}).get('command') or ''))
    if not exe:
        return None
    return (f'Refused: Windows PowerShell 5.1 strips the double quotes inside a quoted argument it hands to {exe}, '
            f'so {exe} would get mangled text (a filter, a --jq program, a commit message). Run this command with '
            f'the Bash tool (Git Bash) instead, or drop the inner double quotes (gene-hooks; Gene, 10/24/26: "fix '
            f'it so we do the right thing in the first place").')


def main() -> int:
    try:
        why = reason(json.loads(sys.stdin.read() or '{}'))
    except Exception:   # noqa: BLE001 - never trap a session
        return 0
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
