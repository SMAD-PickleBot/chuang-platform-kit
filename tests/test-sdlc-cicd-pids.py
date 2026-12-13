#!/usr/bin/env python3
"""chuang_sdlc.cicd.pids: a process named by its pid and the start a lock recorded (SMADPickleBot #2159, from
warm-dock.py's #1125 check).

Pinned (the positive case first): this very process is alive, its start read near now, and a lock naming it with that
start is alive; a lock whose recorded start is far off (a reused pid) or whose pid is gone is not, and one with no
recorded start is read by the pid; wait_pid sees a child end (with its code where the system gives one) and times out
on one that sleeps, and never waits on a pid whose start differs from the recorded one; other_process's slack; alive
and stop on Windows go through the runner they are given.

Run:  python -B tests/test-sdlc-cicd-pids.py
"""
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))

from chuang_sdlc.cicd import pids as P  # noqa: E402

fails = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"        got  {got!r}\n        want {want!r}")
        fails.append(label)


me = os.getpid()
began = P.proc_started(me)
check("the positive case: this process is alive, its start read within a day of now, and a lock naming it is alive",
      (P.alive(me), began is not None and abs(time.time() - began) < 86400,
       P.lock_alive({'pid': me, 'pid_started': began})),
      (True, True, True))
check("a lock whose recorded start is far from the pid's (a reused pid), or whose pid is gone, is not alive; one with "
      "no recorded start is read by the pid alone",
      (P.lock_alive({'pid': me, 'pid_started': began - 3600}), P.lock_alive({'pid': 0}),
       P.lock_alive({'pid': me, 'pid_started': None}), P.lock_alive({'pid': 99, 'pid_started': 1.0}, alive=lambda p: False)),
      (False, False, True, False))
check("other_process: both known and further apart than the slack; an unknown side is never another process",
      (P.other_process(100.0, 104.0), P.other_process(100.0, 106.0), P.other_process(None, 1.0),
       P.other_process(1.0, None), P.other_process(100.0, 101.0, slack=0.5)),
      (False, True, False, False, True))

flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
quick = subprocess.Popen([sys.executable, '-c', 'import sys; sys.exit(3)'], creationflags=flags, stdin=subprocess.DEVNULL)
ended, code = P.wait_pid(quick.pid, 20)
quick.wait()
check("wait_pid: a child that exits is seen to end, with its exit code on Windows (a pidfd gives none)",
      (ended, code), (True, 3 if os.name == 'nt' else None))
slow = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], creationflags=flags,
                        stdin=subprocess.DEVNULL)
try:
    slow_start = P.proc_started(slow.pid)
    timed = P.wait_pid(slow.pid, 0.3, started=slow_start)
    reused = P.wait_pid(slow.pid, 20, started=(slow_start or 0) + 3600)
    live = P.lock_alive({'pid': slow.pid, 'pid_started': slow_start})
finally:
    slow.kill()
    slow.wait()
check("wait_pid: times out on a child that sleeps; a recorded start that differs is never waited on; it is alive",
      (timed, reused if slow_start is not None else (True, None), live), ((False, None), (True, None), True))

calls = []


class Ran:
    stdout = 'python.exe   4120 Console   1   9,000 K'


if os.name == 'nt':
    check("alive and stop on Windows run tasklist and taskkill through the runner given",
          (P.alive(4120, run=lambda a: (calls.append(a[0]), Ran())[1]), P.alive(77, run=lambda a: Ran()),
           P.stop(4120, run=lambda a: calls.append(a)), calls),
          (True, False, None, ['tasklist', ['taskkill', '/PID', '4120', '/T', '/F']]))

import tempfile  # noqa: E402

lock_path = os.path.join(tempfile.mkdtemp(prefix='pids-'), 'ship.lock')
lock = P.HolderLock(lock_path, stale_s=3600)
first = lock.take()
check("HolderLock, the positive case: take creates the lock naming this process and its start; a live holder's is "
      "not taken again; it is held",
      (first, lock.read().get('pid'), lock.read().get('pid_started') is not None, lock.take(pid=4321), lock.held()),
      (True, me, True, False, True))
check("HolderLock: release by another holder leaves it; by its own removes it; a removed lock is not held",
      (lock.release(pid=4321), lock.release(), lock.held(), os.path.exists(lock_path)), (False, True, False, False))
lock.take(pid=4321, started_at=lambda p: 5.0)
check("HolderLock: a dead holder's lock is removed and taken; hand names another holder",
      (lock.take(alive=lambda p: p != 4321), lock.read()['pid'], (lock.hand(pid=99, started_at=lambda p: 7.0),
                                                                  lock.read()['pid'], lock.read()['pid_started'])[1:]),
      (True, me, (99, 7.0)))
with open(lock_path, 'w', encoding='utf-8') as f:
    f.write('')   # a lock that names no holder
young, old = P.HolderLock(lock_path, 3600), P.HolderLock(lock_path, 3600, now=lambda: time.time() + 7200)
check("HolderLock: a nameless lock is held stale_s from its mtime, then taken; release of a nameless one removes it",
      (young.held(), young.take(), old.held(), old.take(), old.read()['pid'], (old.hand(pid=0), old.release(pid=5))[1]),
      (True, False, False, True, me, False))
os.remove(lock_path)
with open(lock_path, 'w', encoding='utf-8') as f:
    f.write('not json')
check("HolderLock: an unreadable record reads as {} and is released by anyone", (lock.read(), lock.release(pid=5)),
      ({}, True))


class FakeOs:
    """A POSIX os for the module's non-Windows paths: every call a fake, nothing sent to a real process."""
    name = 'posix'
    path = os.path

    def __init__(self, live=(), pidfd=None):
        self.live, self.pidfd, self.signals, self.closed = set(live), pidfd, [], []

    def kill(self, pid, sig):
        if pid not in self.live:
            raise ProcessLookupError(pid)

    def getpgid(self, pid):
        if pid not in self.live:
            raise ProcessLookupError(pid)
        return pid + 1

    def killpg(self, pg, sig):
        self.signals.append((pg, sig))

    def sysconf(self, name):
        return 100

    def pidfd_open(self, pid):
        if isinstance(self.pidfd, BaseException):
            raise self.pidfd
        return self.pidfd

    def close(self, fd):
        self.closed.append(fd)


def fake_open(files):
    def opener(path, *a, **kw):
        import io
        if path not in files:
            raise FileNotFoundError(path)
        return io.StringIO(files[path])
    return opener


real_os = P.os
try:
    fo = FakeOs(live={10})
    P.os = fo
    check("POSIX, the positive case: alive by signal 0; stop signals the process group", (P.alive(10), P.alive(11),
          P.stop(10), P.stop(11), fo.signals), (True, False, None, None, [(11, 15)]))
    stat = '10 (a name) with) S ' + ' '.join(['0'] * 18) + ' 500 0'
    P.open = fake_open({'/proc/10/stat': stat, '/proc/stat': 'cpu 1\nbtime 1000\n'})
    check("  the start from /proc: btime plus ticks over the clock rate; gone is None",
          (P._linux_started(10), P._linux_started(11)), (1005.0, None))
    P.open = fake_open({'/proc/10/stat': stat, '/proc/stat': 'cpu 1\n'})
    check("  no btime line is None", P._linux_started(10), None)
    P.open = fake_open({'/proc/10/stat': stat, '/proc/stat': 'cpu 1\nbtime 1000\n'})
    check("  proc_started reads /proc when there is one", P.proc_started(10) == 1005.0 or not os.path.isdir('/proc'), True)
    keep_select = P.select
    for fd_answer, ready, started, want in ((7, [7], None, (True, None)), (7, [], None, (False, None)),
                                           (7, [7], 1.0, (True, None)), (ProcessLookupError(), [], None, (True, None)),
                                           (PermissionError(), [], None, (None, None))):
        fo = FakeOs(live={10}, pidfd=fd_answer)
        P.os = fo
        P.select = type('S', (), {'select': staticmethod(lambda r, w, x, t, ready=ready: (ready, [], []))})
        kind = type(fd_answer).__name__ if isinstance(fd_answer, BaseException) else 'fd'
        check(f"  wait_pid through a pidfd: {kind} ready={bool(ready)} started={started}",
              P.wait_pid(10, 1, started=started), want)
    P.select = keep_select

    class NoPidfd(FakeOs):
        @property
        def pidfd_open(self):
            raise AttributeError('pidfd_open')
    P.os = NoPidfd()
    check("  no pidfd on this system: no way to wait", P.wait_pid(10, 1), (None, None))
finally:
    P.os = real_os
    if 'open' in vars(P):
        del P.open

lock_path2 = os.path.join(tempfile.mkdtemp(prefix='pids-'), 'ship.lock')
racer = P.HolderLock(lock_path2, 3600)
with open(lock_path2, 'w', encoding='utf-8') as f:
    f.write('{"pid": 4321}')
real_remove = os.remove


def _busy(p):
    raise PermissionError('busy')


def _gone(p):
    raise FileNotFoundError(p)


try:
    os.remove = _busy
    check("HolderLock: a dead holder's lock that cannot be removed is not taken",
          racer.take(alive=lambda p: False, started_at=lambda p: None), False)
    os.remove = _gone
    check("HolderLock: a lock gone under us is tried again, twice at most", racer.take(alive=lambda p: False,
          started_at=lambda p: None), False)
    os.remove = _busy
    check("HolderLock: a release that cannot remove the file says so", racer.release(pid=4321), False)
finally:
    os.remove = real_remove
real_remove(lock_path2)

print()
print(f"{len(fails)} failure(s)" + (":" if fails else ""))
for f in fails:
    print(f"  - {f}")
sys.exit(1 if fails else 0)
