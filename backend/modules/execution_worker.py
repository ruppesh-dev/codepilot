"""Untrusted-side test runner. Runs INSIDE the sandbox (a restricted subprocess or a Docker container).

    python -I -S -B execution_worker.py <workdir> <entrypoint> <per_test_timeout_seconds>

<workdir>/solution.py   the candidate's code
<workdir>/calls.json    [{"id": ..., "args": [...]}]   test INPUTS only
Writes <workdir>/results.json   {"results": [{"id", "ok", "value" | "error"}], "load_error": str | None}

Design rules (see modules/sandbox_module.py):
  * Expected answers are NEVER given to this process. The server compares the returned values itself, so candidate
    code cannot read, print or hard-code the hidden tests' answers.
  * Everything the worker needs is read and the result file is opened BEFORE the audit policy is installed; the input
    files are deleted from disk, so the candidate's code finds nothing to read.
  * An audit hook then denies: network, spawning / exec / fork, killing processes, ctypes, reading anywhere except the
    scratch folder and the Python standard library, and writing anywhere except the scratch folder.
    An audit hook is defence in depth, not a perfect jail; Docker mode adds the real boundary.
  * This file must not import anything from the application.
"""
from __future__ import annotations

import builtins
import io
import json
import os
import signal
import sys
import sysconfig
import traceback
from contextlib import redirect_stderr, redirect_stdout

WORKDIR = os.path.realpath(sys.argv[1])
ENTRYPOINT = sys.argv[2]
PER_TEST_TIMEOUT = max(1, int(sys.argv[3])) if len(sys.argv) > 3 else 5


class TestTimeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise TestTimeout("time limit exceeded")


def _normalise(value):
    if isinstance(value, (tuple, list)):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalise(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(_normalise(v) for v in value)
    return value


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)[:500]


def _clone(value):
    return json.loads(json.dumps(value))


# ---------------------------------------------------------------- 1. read everything we need, then remove it from disk
with open(os.path.join(WORKDIR, "solution.py"), encoding="utf-8") as fh:
    SOURCE = fh.read()
with open(os.path.join(WORKDIR, "calls.json"), encoding="utf-8") as fh:
    CALLS = json.load(fh)
for name in ("solution.py", "calls.json"):
    os.remove(os.path.join(WORKDIR, name))
RESULT_FD = os.open(os.path.join(WORKDIR, "results.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)

LOAD_ERROR = None
try:
    COMPILED = compile(SOURCE, "solution.py", "exec")
except SyntaxError as exc:
    COMPILED = None
    LOAD_ERROR = f"SyntaxError: {exc.msg} (line {exc.lineno})"

# ---------------------------------------------------------------- 2. the audit policy
_READ_ROOTS = {WORKDIR, sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
for _key in ("stdlib", "platstdlib"):
    _READ_ROOTS.add(sysconfig.get_paths().get(_key) or "")
READ_ROOTS = tuple(sorted({os.path.realpath(p) for p in _READ_ROOTS if p}))
READ_FILES = {"/dev/null", "/dev/urandom", "/dev/random"}
DENY_PREFIXES = ("socket.", "ctypes.", "pty.", "webbrowser.", "smtplib.", "ftplib.", "urllib.Request", "http.client.")
DENY_EVENTS = {
    "subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn", "os.startfile",
    "os.kill", "os.killpg", "os.setsid", "os.setpgid", "os.chroot", "os.setuid", "os.setgid", "os.fchdir",
    "signal.pthread_kill", "winreg.OpenKey",
}
DENY_IMPORTS = {"ctypes", "_ctypes", "cffi", "_cffi_backend", "_posixsubprocess", "pty"}
PATH_EVENTS_READ = {"os.listdir", "os.scandir", "os.chdir", "glob.glob", "glob.glob/2", "os.stat", "os.lstat"}
PATH_EVENTS_WRITE = {
    "os.mkdir", "os.rmdir", "os.remove", "os.rename", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.chown",
    "os.utime", "os.mkfifo", "os.mknod", "shutil.copyfile", "shutil.copytree", "shutil.rmtree", "shutil.move", "shutil.chown",
}


def _under(path, roots) -> bool:
    real = os.path.realpath(os.fsdecode(path))
    return any(real == r or real.startswith(r + os.sep) for r in roots)


def _deny(what: str):
    raise PermissionError(f"sandbox: {what} is not allowed")


def _audit(event: str, args: tuple) -> None:
    if event == "open":
        path, _mode, flags = args
        if isinstance(path, int):
            return  # opening by file descriptor (already-open file)
        writing = bool(flags is not None and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
        if writing:
            if not _under(path, (WORKDIR,)):
                _deny("writing outside the scratch folder")
        elif os.fsdecode(path) not in READ_FILES and not _under(path, READ_ROOTS):
            _deny("reading this path")
        return
    if event == "import":
        top = str(args[0]).split(".")[0]
        if top in DENY_IMPORTS:
            _deny(f"importing {top}")
        return
    if event in DENY_EVENTS or event.startswith(DENY_PREFIXES):
        _deny(event.split(".")[0] + " access" if "." in event else event)
    if event in PATH_EVENTS_WRITE:
        for a in args:
            if isinstance(a, (str, bytes, os.PathLike)) and not _under(a, (WORKDIR,)):
                _deny("changing files outside the scratch folder")
    elif event in PATH_EVENTS_READ:
        a = args[0] if args else None
        if isinstance(a, (str, bytes, os.PathLike)) and not _under(a, READ_ROOTS):
            _deny("listing this path")


# ---------------------------------------------------------------- 3. run the candidate's code
def _write_results(payload: dict) -> None:
    os.write(RESULT_FD, json.dumps(payload).encode("utf-8"))
    os.close(RESULT_FD)
    sys.stdout.flush()
    os._exit(0)  # skip atexit handlers the candidate may have registered


def main() -> None:
    results = []
    namespace: dict = {"__name__": "candidate_solution", "__builtins__": builtins}
    func = None
    load_error = LOAD_ERROR
    sys.addaudithook(_audit)
    signal.signal(signal.SIGALRM, _alarm)
    if COMPILED is not None:
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                exec(COMPILED, namespace)  # noqa: S102 - this IS the sandboxed execution of untrusted code
        except BaseException:  # noqa: BLE001
            load_error = traceback.format_exc(limit=3).strip().splitlines()[-1][:300]
    if load_error is None:
        func = namespace.get(ENTRYPOINT)
        if not callable(func):
            load_error = f"Function `{ENTRYPOINT}` is not defined."

    for call in CALLS:
        entry = {"id": call.get("id")}
        if load_error:
            entry.update(ok=False, error=load_error.splitlines()[-1][:300])
            results.append(entry)
            continue
        signal.alarm(PER_TEST_TIMEOUT)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                value = func(*[_clone(a) for a in call.get("args", [])])
            entry.update(ok=True, value=_jsonable(_normalise(value)))
        except TestTimeout:
            entry.update(ok=False, error=f"Time limit exceeded ({PER_TEST_TIMEOUT}s)")
        except BaseException as exc:  # noqa: BLE001 - report any candidate error, including SystemExit
            entry.update(ok=False, error=f"{type(exc).__name__}: {str(exc)[:200]}")
        finally:
            signal.alarm(0)
        results.append(entry)
    _write_results({"results": results, "load_error": load_error})


main()
