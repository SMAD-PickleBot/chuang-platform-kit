#!/usr/bin/env python3
"""No file content through the shell: a PreToolUse hook on Bash and PowerShell.

Gene, 10/10/26 8:11 AM PT, after a session wrote a scratch YAML with `python -c ... open(...,'w')`
on the day the shared rule "Never write file content through the shell" already existed (and a heredoc
edit of a workflow the night before): "Yes do write hook and make sure all sessions use it". A rule a
session must remember slips when it is in a hurry; this does not.

Refused (exit 2, the reason on stderr, which Claude reads):
  - text a session authors sent into a file: `cat > f`, `echo ... > f`, `printf ... >> f`, a heredoc
    into a file or `tee`;
  - in-place edits: `sed -i`, `perl -i`;
  - inline programs that write files: `python -c` / `python - <<` / `node -e` with open(..., 'w'|'a'|'x'),
    write_text, write_bytes, json.dump/yaml.safe_dump into open(), fs.writeFileSync/appendFileSync;
  - PowerShell's Set-Content, Add-Content, Out-File, [IO.File]::Write*, New-Item -Value.
Allowed: a program writing its own output (a build's dist/, tar, gcloud storage cp, git), a program's
stdout captured to a file (`python report.py > out.txt`), `> /dev/null`, `2>&1`, `$null`, and a heredoc
fed to a command that writes no file (`git commit -F - <<'EOF'`).
Allowed since 1.50.0 (chuang-platform-kit-tickets #240): a Bash redirection, heredoc, tee or `sed -i` whose every target
is a scratch file, one under the temp folder (a session's scratchpad is there) and in no git checkout. A path is read
as written, `$TEMP`, `$TMPDIR` and a variable the same command sets to a plain path filled in; one that cannot be read
(another variable, a relative path, a `..`) is not scratch. An inline program and PowerShell are refused as before: what
they write cannot be read from the command.

Reads the hook's JSON on stdin ({"tool_name", "tool_input": {"command"}}); anything unreadable passes.
"""
import json
import os
import re
import sys
import tempfile

SINKS = r'(?:/dev/null|\$null|nul|&\d|/dev/std(?:out|err))'
# A redirection into a file: > or >> not preceded by a digit (2>) and not to a sink.
REDIRECT = re.compile(r'(?<![\d&>=-])>>?\s*(?!' + SINKS + r'(?:\s|$|[;|&)]))[^\s;|&)]')
AUTHORS = re.compile(r'(?:^|[;&|(]\s*|\bthen\s+|\bdo\s+)(?:cat|echo|printf)\b[^;|&]*?(?<![\d&>=-])>>?\s*(?!' + SINKS + r'\b)\S')
HEREDOC = re.compile(r'<<-?\s*[\'"]?(\w+)')
TEE_FILE = re.compile(r'\btee\b(?:\s+-a)?\s+(?!' + SINKS + r')[^\s|;&]')
IN_PLACE = re.compile(r'\b(?:sed|perl)\s+(?:-[a-zA-Z]*\s+)*-[a-zA-Z]*i(?:\b|[.=\'"])')
INLINE = re.compile(r'\b(?:python3?|py)\s+(?:-[a-zA-Z]+\s+)*(?:-c\b|-\s*<<)|\bnode\s+(?:-e|--eval)\b')
WRITES = re.compile(r"open\([^)]*,\s*['\"][wax]|write_text\(|write_bytes\(|writeFileSync|appendFileSync|createWriteStream"
                    r"|(?:json|yaml)\.(?:safe_)?dump\([^)]*open\(")
POWERSHELL = re.compile(r'\b(?:Set-Content|Add-Content|Out-File)\b|\[(?:System\.)?IO\.File\]::(?:Write|Append)|\bNew-Item\b[^;|]*-Value\b', re.I)
COMMIT_MESSAGE = re.compile(r'\bgit\b[^;|&]*\bcommit\b[^;|&]*-F\s*-')


def strip_quotes(cmd: str) -> str:
    """The command with quoted strings emptied, so a '>' inside an argument is not a redirection."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", '""', cmd)


def heredoc_bodies(cmd: str) -> str:
    """The command with every heredoc body removed (a commit message may say 'x > y')."""
    lines, out, end = cmd.split('\n'), [], None
    for line in lines:
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        m = HEREDOC.search(line)
        if m:
            end = m.group(1)
    return '\n'.join(out)


def masked(cmd: str) -> str:
    """The command with every character inside quotes an `x`, the same length, so a place found in it is that place in `cmd`."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", lambda m: 'x' * len(m.group(0)), cmd, flags=re.S)


def _norm(path: str) -> str:
    """A path to compare: forward slashes, `/c/x` as `c:/x`, lower case on Windows."""
    p = re.sub(r'^/([a-zA-Z])/', r'\1:/', path.replace('\\', '/')) if os.name == 'nt' else path
    return (p.lower() if os.name == 'nt' else p).rstrip('/')


def scratch_roots() -> list:
    """The temp folders, as a command may name them."""
    named = [os.environ.get(k) for k in ('TEMP', 'TMP', 'TMPDIR')] + [tempfile.gettempdir(), '/tmp']
    return sorted({_norm(p) for p in named if p and len(_norm(p)) > 3})


def is_scratch(word: str, cmd: str) -> bool:
    """Whether a target written in `cmd` is a file under the temp folder that no git checkout holds."""
    path = re.sub(r'["\']', '', word)
    for _ in range(3):   # a variable the command itself sets, or the temp folder's own
        m = re.match(r'\$\{?(\w+)\}?', path)
        if not m:
            break
        sets = re.findall(r'(?:^|[;&|\s])' + m.group(1) + r'=("[^"]*"|\'[^\']*\'|[^\s;&|]+)', cmd)
        value = sets[0].strip('"\'') if len(sets) == 1 else (
            tempfile.gettempdir() if not sets and m.group(1) in ('TEMP', 'TMP', 'TMPDIR') else '')
        if not value:
            return False
        path = value + path[m.end():]
    p = _norm(path)
    if re.search(r'[$`*?]|(?:^|/)\.\.(?:/|$)', p):
        return False
    root = next((r for r in scratch_roots() if p.startswith(r + '/')), None)
    if not root:
        return False
    at = p.rsplit('/', 1)[0]
    while len(at) >= len(root):
        if os.path.exists(at + '/.git'):
            return False   # a clone or a worktree in the temp folder is a project
        at = at.rsplit('/', 1)[0]
    return True


def write_targets(cmd: str) -> list:
    """Every file a redirection or `tee` in `cmd` names, as written (the sinks left out)."""
    mask, out = masked(cmd), []
    for m in re.finditer(r'(?<![\d&>=<-])>>?\s*([^\s;|&)]+)|\btee\b((?:\s+[^\s;|&)]+)+)', mask):
        if m.group(1):
            out.append(cmd[m.start(1):m.end(1)])
        else:
            words = re.finditer(r'\S+', mask[m.start(2):m.end(2)])
            out += [w for w in (cmd[m.start(2) + x.start():m.start(2) + x.end()] for x in words)
                    if not re.match(r'-|\d*[<>]', w)]
    return [w for w in out if not re.fullmatch(SINKS, w)]


def in_place_files(cmd: str) -> list:
    """The files each `sed -i` / `perl -i` in `cmd` edits, as written; [''] for one that names none (`xargs sed -i`)."""
    mask, out = masked(cmd), []
    for m in re.finditer(r'\b(?:sed|perl)\b([^;|&\n]*)', mask):
        if not IN_PLACE.search(mask[m.start():m.end()]):
            continue
        words = [cmd[m.start(1) + x.start():m.start(1) + x.end()] for x in re.finditer(r'\S+', mask[m.start(1):m.end(1)])]
        files, script, skip = [], False, False
        for w in words:
            if skip:
                skip = False
            elif w.startswith('-'):
                skip = bool(re.fullmatch(r'-[a-zA-Z]*[ef]', w))
                script = script or skip
            else:
                files.append(w)
        files = files if script else files[1:]   # with no -e the first word is the script
        out += files or ['']
    return out


def refusal(tool: str, cmd: str):
    """Why `cmd` writes authored text into a file, or None."""
    if tool == 'PowerShell':
        if POWERSHELL.search(cmd):
            return 'PowerShell Set-Content / Add-Content / Out-File / [IO.File]::Write / New-Item -Value writes a file'
        return None
    if INLINE.search(cmd) and WRITES.search(cmd):
        return 'an inline python/node program writes a file'
    bare = heredoc_bodies(cmd)
    head = strip_quotes(bare)
    if IN_PLACE.search(head):
        files = in_place_files(bare)
        if not files or not all(is_scratch(f, bare) for f in files):
            return 'sed -i / perl -i edits a file in place'
    targets = write_targets(bare)
    if targets and all(is_scratch(t, bare) for t in targets):
        return None
    has_heredoc = bool(HEREDOC.search(cmd))
    if AUTHORS.search(head):
        return 'cat / echo / printf sends text into a file'
    if has_heredoc and not COMMIT_MESSAGE.search(head) and (REDIRECT.search(head) or TEE_FILE.search(head)):
        return 'a heredoc is written into a file'
    if TEE_FILE.search(head) and re.search(r'\b(?:echo|printf|cat)\b[^|]*\|\s*tee\b', head):
        return 'echo / printf / cat piped into tee writes a file'
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = event.get('tool_name', '')
    cmd = (event.get('tool_input') or {}).get('command', '')
    if tool not in ('Bash', 'PowerShell') or not cmd:
        return 0
    why = refusal(tool, cmd)
    if not why:
        return 0
    print(f'Refused: {why}. File content goes through the Write tool (a new file) or the Edit tool (a change), '
          'never the shell (claude-shared/CLAUDE.md, "Never write file content through the shell"; '
          'Gene, 10/10/26: enforced by claude-shared/hooks/no-shell-writes.py). A program writing its own '
          'output (a build, tar, gcloud, git) is fine, and so is a scratch file under the temp folder named by its '
          'full path; text you author into a project is not.', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
