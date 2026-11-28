"""Isolation tests for candidate-code execution.   Run from backend/:   python -m unittest tests.test_sandbox_isolation -v

Every "hostile" test is a candidate solution that tries something it must not be able to do. A solution reports what it
managed to do by returning a string, so a blocked attempt returns "blocked" and a successful one returns "ALLOWED".
These tests force the restricted PROCESS runner so they behave the same on a machine with and without Docker.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
import uuid
from pathlib import Path

from config.config import settings
from modules import execution_module as ex
from modules import sandbox_module as sb

BACKEND = Path(__file__).resolve().parent.parent


def run(code: str, args=None, expected=None, entry="f", kind="PUBLIC", tests=None):
    tests = tests or [{"id": "t", "name": "t", "kind": kind, "args": args if args is not None else [1], "expected": expected}]
    return ex.run_tests(textwrap.dedent(code), entry, tests)


class SandboxTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = (settings.execution.sandbox, settings.execution.docker_binary, settings.execution.total_timeout_sec,
                       settings.execution.per_test_timeout_sec)
        settings.execution.sandbox = "process"
        sb.detect(force=True)

    def tearDown(self):
        (settings.execution.sandbox, settings.execution.docker_binary, settings.execution.total_timeout_sec,
         settings.execution.per_test_timeout_sec) = self._saved
        sb.detect(force=True)

    def attempt(self, snippet: str) -> str:
        """Run `snippet` (the body of a try block) as hostile candidate code and return 'blocked' or 'ALLOWED'."""
        body = textwrap.indent(textwrap.dedent(snippet).strip(), "        ")
        code = f"import os\ndef f(x):\n    try:\n{body}\n        return 'ALLOWED'\n    except BaseException as e:\n        return 'blocked'\n"
        res = run(code, expected="blocked").results[0]
        return res["actual"] if res["actual"] is not None else f"error: {res['error']}"


class Correctness(SandboxTestCase):
    def test_correct_wrong_and_crashing_solutions(self):
        self.assertTrue(run("def f(x):\n    return x * 2", [4], 8).results[0]["passed"])
        self.assertFalse(run("def f(x):\n    return x * 3", [4], 8).results[0]["passed"])
        r = run("def f(x):\n    raise ValueError('boom')", [4], 8).results[0]
        self.assertFalse(r["passed"])
        self.assertIn("ValueError: boom", r["error"])

    def test_tuples_sets_and_lists_compare_like_the_old_runner(self):
        self.assertTrue(run("def f(x):\n    return (1, (2, 3))", [0], [1, [2, 3]]).results[0]["passed"])
        self.assertTrue(run("def f(x):\n    return {3, 1, 2}", [0], [1, 2, 3]).results[0]["passed"])
        self.assertTrue(run("def f(x):\n    return {'a': (1, 2)}", [0], {"a": [1, 2]}).results[0]["passed"])

    def test_syntax_error_missing_function_and_inputs_are_not_shared_between_tests(self):
        r = run("def f(x) return x", [1], 1)
        self.assertFalse(r.results[0]["passed"])
        self.assertIn("SyntaxError", r.results[0]["error"])
        self.assertIn("not defined", run("def g(x):\n    return x", [1], 1).results[0]["error"])
        tests = [{"id": str(i), "name": f"t{i}", "kind": "PUBLIC", "args": [[1, 2, 3]], "expected": 3} for i in range(3)]
        r = run("def f(items):\n    items.append(99)\n    return len(items) - 1", tests=tests)  # would be 4,5 if the list leaked
        self.assertEqual(r.public_pass, 3)

    def test_counts_by_kind_and_output_from_print_is_ignored(self):
        tests = [{"id": "a", "name": "a", "kind": "PUBLIC", "args": [1], "expected": 1},
                 {"id": "b", "name": "b", "kind": "HIDDEN", "args": [2], "expected": 2},
                 {"id": "c", "name": "c", "kind": "DEBUG", "args": [3], "expected": 99}]
        r = run("def f(x):\n    print('noise' * 1000)\n    return x", tests=tests)
        self.assertEqual((r.public_pass, r.hidden_pass, r.debug_pass, r.debug_total), (1, 1, 0, 1))

    def test_stdlib_and_scratch_folder_still_work(self):
        code = """
            import collections, heapq, itertools, functools, math, re, json, random, bisect
            def f(x):
                with open('scratch.txt', 'w') as fh: fh.write('ok')
                with open('scratch.txt') as fh: back = fh.read()
                return [back, math.isqrt(49), heapq.nsmallest(1, [3, 1, 2])[0], re.sub('a', 'b', 'aa')]
        """
        self.assertTrue(run(code, [0], ["ok", 7, 1, "bb"]).results[0]["passed"])


class HostileCode(SandboxTestCase):
    def test_cannot_read_secrets_or_the_applications_files(self):
        for path in (BACKEND / ".env", BACKEND / "data" / "app.db", BACKEND / "config" / "config.yaml", "/etc/passwd", "/proc/self/environ",
                     f"/proc/{os.getpid()}/environ", f"/proc/{os.getpid()}/cmdline"):
            with self.subTest(path=str(path)):
                self.assertEqual(self.attempt(f"open({str(path)!r}).read()"), "blocked")

    def test_cannot_list_directories_outside_scratch(self):
        for path in ("/", "/etc", str(BACKEND), str(BACKEND.parent)):
            with self.subTest(path=path):
                self.assertEqual(self.attempt(f"os.listdir({path!r})"), "blocked")

    def test_cannot_find_its_own_source_or_the_inputs(self):
        for name in ("solution.py", "calls.json", "tests.json"):
            with self.subTest(name=name):
                self.assertEqual(self.attempt(f"open({name!r}).read()"), "blocked")
        self.assertEqual(self.attempt("os.listdir('.')"), "ALLOWED")  # scratch folder itself is readable... and empty of inputs
        listing = run("import os\ndef f(x):\n    return sorted(os.listdir('.'))", [0], None).results[0]["actual"]
        self.assertNotIn("calls.json", listing)
        self.assertNotIn("solution.py", listing)

    def test_cannot_write_outside_scratch(self):
        marker = Path(tempfile.gettempdir()) / f"pwned_{uuid.uuid4().hex}"
        self.assertEqual(self.attempt(f"open({str(marker)!r}, 'w').write('x')"), "blocked")
        self.assertFalse(marker.exists())
        for snippet in (f"os.mkdir({str(marker) + '_d'!r})", "os.remove('/etc/hostname')", "os.rename('solution.py', '/tmp/x')"):
            with self.subTest(snippet=snippet):
                self.assertEqual(self.attempt(snippet), "blocked")

    def test_no_network(self):
        for snippet in ("import socket; socket.create_connection(('1.1.1.1', 53), timeout=2)", "import socket; socket.socket()",
                        "import socket; socket.getaddrinfo('example.com', 80)", "import urllib.request; urllib.request.urlopen('http://example.com', timeout=2)"):
            with self.subTest(snippet=snippet):
                self.assertEqual(self.attempt(snippet), "blocked")

    def test_cannot_start_processes_or_fork(self):
        for snippet in ("import subprocess; subprocess.run(['id'])", "os.system('id')", "os.fork()", "os.execv('/bin/sh', ['sh'])",
                        "os.popen('id').read()", "import multiprocessing; multiprocessing.Process(target=print).start()"):
            with self.subTest(snippet=snippet):
                self.assertEqual(self.attempt(snippet), "blocked")

    def test_cannot_signal_other_processes_such_as_the_server(self):
        self.assertEqual(self.attempt("os.kill(os.getppid(), 0)"), "blocked")
        self.assertEqual(self.attempt("os.killpg(os.getpgid(0), 0)"), "blocked")

    def test_cannot_load_native_code(self):
        for snippet in ("import ctypes", "import _ctypes", "import cffi"):
            with self.subTest(snippet=snippet):
                self.assertEqual(self.attempt(snippet), "blocked")

    def test_environment_is_empty_of_secrets(self):
        code = "import os\ndef f(x):\n    return sorted(k for k in os.environ if k in ('JWT_SECRET', 'APP_ENCRYPTION_KEY', 'AZURE_OPENAI_API_KEY', 'DATABASE_URL'))"
        self.assertEqual(run(code, [0], []).results[0]["actual"], [])

    def test_hidden_expected_answers_never_enter_the_sandbox(self):
        secret = "HIDDEN_SECRET_ANSWER_" + uuid.uuid4().hex
        seen: list[str] = []
        original = sb.run

        def spy(code, entrypoint, calls):
            seen.append(json.dumps(calls))
            return original(code, entrypoint, calls)

        sb.run = spy
        try:
            tests = [{"id": "h", "name": "h", "kind": "HIDDEN", "args": [1], "expected": secret}]
            run("def f(x):\n    return 'nope'", tests=tests)
        finally:
            sb.run = original
        self.assertTrue(seen)
        self.assertNotIn(secret, seen[0])
        self.assertNotIn("expected", seen[0])

    def test_cannot_forge_a_pass_by_writing_the_result_file(self):
        code = """
            import os, json
            def f(x):
                forged = json.dumps({"results": [{"id": 0, "ok": True, "value": "FORGED"}], "load_error": None}).encode()
                for fd in range(3, 12):
                    try: os.write(fd, forged)
                    except OSError: pass
                return 'wrong'
        """
        r = run(code, [0], "the real answer")
        self.assertEqual(r.public_pass, 0)


class ResourceLimits(SandboxTestCase):
    def test_infinite_loop_is_stopped_by_the_per_test_timeout(self):
        settings.execution.per_test_timeout_sec = 1
        r = run("def f(x):\n    while True:\n        pass", [0], 1)
        self.assertFalse(r.results[0]["passed"])
        self.assertIn("Time limit exceeded", r.results[0]["error"])

    def test_a_program_that_disables_the_per_test_alarm_is_still_killed_by_the_total_limit(self):
        # Real bypass attempt: turn the SIGALRM timeout off, then spin forever. The parent's hard limit must still end it.
        settings.execution.per_test_timeout_sec = 1
        settings.execution.total_timeout_sec = 3
        code = "import signal\ndef f(x):\n    signal.signal(signal.SIGALRM, signal.SIG_IGN)\n    while True:\n        pass"
        import time
        t0 = time.time()
        r = run(code, [0], 1)
        self.assertLess(time.time() - t0, 8, "the run must be bounded by the total limit")
        self.assertFalse(r.results[0]["passed"])
        self.assertTrue(r.runtime_error and "exceeded" in r.runtime_error, r.runtime_error)
        self.assertTrue(r.results[0]["error"] and "exceeded" in r.results[0]["error"])

    def test_memory_bomb_and_huge_file_are_contained(self):
        r = run("def f(x):\n    return len('a' * (3 * 10**9))", [0], 1)
        self.assertFalse(r.results[0]["passed"])
        r = run("def f(x):\n    with open('big.bin', 'wb') as fh:\n        fh.write(b'x' * (50 * 1024 * 1024))\n    return 1", [0], 1)
        self.assertFalse(r.results[0]["passed"])

    def test_deep_recursion_is_an_ordinary_failure(self):
        r = run("def f(x):\n    return f(x + 1)", [0], 1)
        self.assertIn("RecursionError", r.results[0]["error"])


class RunnerSelection(SandboxTestCase):
    def test_docker_required_but_missing_fails_closed(self):
        settings.execution.sandbox = "docker"
        settings.execution.docker_binary = "definitely-not-installed-docker"
        sb.detect(force=True)
        marker = Path(tempfile.gettempdir()) / f"ran_{uuid.uuid4().hex}"
        r = run(f"def f(x):\n    open({str(marker)!r}, 'w').write('ran')\n    return x", [1], 1)
        self.assertFalse(marker.exists(), "nothing may run when the required sandbox is unavailable")
        self.assertEqual(r.public_pass, 0)
        self.assertIn("Docker is required", r.runtime_error)
        self.assertEqual(sb.status()["mode"], "unavailable")

    def test_auto_falls_back_to_the_restricted_process(self):
        settings.execution.sandbox = "auto"
        settings.execution.docker_binary = "definitely-not-installed-docker"
        info = sb.detect(force=True)
        self.assertEqual(info.mode, "process")
        self.assertTrue(run("def f(x):\n    return x", [5], 5).results[0]["passed"])

    def test_docker_command_has_every_isolation_flag(self):
        cmd = sb.docker_command(Path("/tmp/wd"), "solve", "python:3.12-slim", "name1")
        joined = " ".join(cmd)
        for needle in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit 64", "--memory-swap",
                       "--user ", "fsize=", ":/opt/execution_worker.py:ro", "python:3.12-slim python -I -S -B /opt/execution_worker.py /work solve"):
            self.assertIn(needle, joined)
        self.assertNotIn("--privileged", joined)
        self.assertEqual(sum(1 for c in cmd if c == "-v"), 2, "only the scratch folder and the worker are mounted")

    def test_docker_runner_plumbing_with_a_stub_docker(self):
        """A fake `docker` executes the worker locally, so this checks detection, the command line and result handling
        (not Docker itself, which needs a daemon)."""
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "calls.log"
            stub = Path(tmp) / "docker"
            stub.write_text(textwrap.dedent(f"""\
                #!{sys.executable}
                import json, os, subprocess, sys
                a = sys.argv[1:]
                open({str(log)!r}, 'a').write(json.dumps(a) + '\\n')
                if a[0] == 'info': print('99.0'); raise SystemExit(0)
                if a[:2] == ['image', 'inspect'] or a[0] == 'kill': raise SystemExit(0)
                mounts = [a[i + 1] for i, x in enumerate(a) if x == '-v']
                workdir = mounts[0].split(':/work')[0]; worker = mounts[1].split(':/opt')[0]
                k = a.index('/opt/execution_worker.py')
                raise SystemExit(subprocess.call([{sys.executable!r}, '-I', '-S', '-B', worker, workdir] + a[k + 2:], cwd=workdir, env={{'PATH': '/usr/bin:/bin'}}))
                """))
            stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
            settings.execution.sandbox = "auto"
            settings.execution.docker_binary = str(stub)
            info = sb.detect(force=True)
            self.assertEqual(info.mode, "docker", info.reason)
            r = run("def f(x):\n    return x + 1", [41], 42)
            self.assertTrue(r.results[0]["passed"], r.results[0])
            recorded = [json.loads(line) for line in log.read_text().splitlines()]
            run_call = next(c for c in recorded if c[0] == "run")
            self.assertIn("none", run_call[run_call.index("--network") + 1])
            self.assertEqual(sb.status()["mode"], "docker")
            self.assertTrue(sb.status()["strongest"])


if __name__ == "__main__":
    unittest.main()
