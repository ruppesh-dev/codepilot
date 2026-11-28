"""Where untrusted candidate code runs.

Two runners share ONE worker script (modules/execution_worker.py) and one contract: the sandbox receives the candidate's
code and test INPUTS only, and returns raw values. The server compares against the expected answers, so the sandbox
never holds hidden-test answers.

  docker    `docker run` with no network, memory / cpu / process / file-size limits, a read-only root filesystem,
            all capabilities dropped, no-new-privileges, and a non-root user. This is the real isolation boundary.
  process   a child process under rlimits, an empty environment, its own scratch folder and the worker's audit policy
            (no network, no spawning, no killing, no file access outside scratch + the standard library).
            Strong for an in-process fallback but not a jail: prefer Docker in production.
  unavailable  EXEC_SANDBOX=docker was requested but Docker cannot be used. Execution FAILS CLOSED (nothing runs).

Selection (config `execution.sandbox` / env EXEC_SANDBOX):  auto (default) = Docker when the daemon is reachable and the
image is present, otherwise process;  docker = Docker or nothing;  process = never use Docker.
"""
from __future__ import annotations

import json
import logging
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from config.config import settings

logger = logging.getLogger(__name__)

WORKER_PATH = Path(__file__).resolve().parent / "execution_worker.py"
WORKER_JS_PATH = Path(__file__).resolve().parent / "execution_worker_js.js"
RESULT_FILE = "results.json"
RESULT_MAX_BYTES = 2_000_000
FILE_SIZE_LIMIT = 2_000_000  # bytes a program may write
_DETECT_TTL = 60.0
_cache: dict = {"at": 0.0, "info": None}
_PROCESS_ENV = {"PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0", "LANG": "C.UTF-8"}
# Node needs a slightly richer PATH so `node` resolves on typical installs.
_JS_ENV = {**_PROCESS_ENV, "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}


@dataclass(frozen=True)
class SandboxInfo:
    mode: str  # docker | process | unavailable
    reason: str
    image: str | None = None


def _docker(*args: str, timeout: float = 6.0) -> subprocess.CompletedProcess:
    return subprocess.run([settings.execution.docker_binary, *args], capture_output=True, text=True, timeout=timeout)


def _docker_ready() -> tuple[bool, str]:
    binary = settings.execution.docker_binary
    if not shutil.which(binary):
        return False, f"`{binary}` is not installed"
    try:
        info = _docker("info", "--format", "{{.ServerVersion}}")
        if info.returncode != 0:
            first = (info.stderr or "").strip().splitlines()
            return False, (first[0][:140] if first else "the Docker daemon is not reachable")
        image = settings.execution.docker_image
        if _docker("image", "inspect", image).returncode != 0:
            return False, f"image {image} is not present (run: docker pull {image})"
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, f"Docker did not respond ({type(exc).__name__})"
    return True, ""


def detect(force: bool = False) -> SandboxInfo:
    """Which runner is in use right now (cached for a minute: Docker can come and go)."""
    now = time.monotonic()
    if not force and _cache["info"] is not None and now - _cache["at"] < _DETECT_TTL:
        return _cache["info"]
    want = (settings.execution.sandbox or "auto").strip().lower()
    image = settings.execution.docker_image
    if want == "process":
        info = SandboxInfo("process", "restricted process mode (EXEC_SANDBOX=process)")
    else:
        ok, why = _docker_ready()
        if ok:
            info = SandboxInfo("docker", f"Docker container, image {image}", image)
        elif want == "docker":
            info = SandboxInfo("unavailable", f"Docker is required (EXEC_SANDBOX=docker) but cannot be used: {why}", image)
        else:
            info = SandboxInfo("process", f"restricted process mode: Docker not usable ({why})", image)
    if _cache["info"] is None or _cache["info"].mode != info.mode:
        logger.warning("Code execution sandbox: %s (%s)", info.mode, info.reason)
    _cache.update(at=now, info=info)
    return info


def status() -> dict:
    """For the platform admin: which sandbox is active, what it enforces, and how to get the strongest one."""
    info = detect(force=True)
    ex = settings.execution
    protections = {
        "docker": ["no network", "read-only filesystem", f"{ex.memory_limit_mb} MB memory", "1 CPU", "64 processes", "all capabilities dropped",
                   "non-root user", "expected answers never enter the sandbox"],
        "process": ["no network (audit policy)", "no process spawning or killing", "file access limited to a scratch folder + standard library",
                    f"{ex.memory_limit_mb} MB memory", "CPU / file-size / open-file limits", "empty environment (no secrets)",
                    "expected answers never enter the sandbox"],
        "unavailable": ["nothing runs until Docker is available"],
    }[info.mode]
    return {**asdict(info), "configured": ex.sandbox, "per_test_timeout_sec": ex.per_test_timeout_sec, "total_timeout_sec": ex.total_timeout_sec,
            "memory_limit_mb": ex.memory_limit_mb, "protections": protections, "strongest": info.mode == "docker"}


# --------------------------------------------------------------------------------------------- runners
def _limit_resources() -> None:  # pragma: no cover - runs in the child between fork and exec
    mem = settings.execution.memory_limit_mb * 1024 * 1024
    for res, soft in (
        (resource.RLIMIT_AS, mem),
        (resource.RLIMIT_CPU, settings.execution.total_timeout_sec),
        (resource.RLIMIT_NPROC, 16),
        (resource.RLIMIT_FSIZE, FILE_SIZE_LIMIT),
        (resource.RLIMIT_NOFILE, 64),
        (resource.RLIMIT_CORE, 0),
    ):
        try:
            resource.setrlimit(res, (soft, soft))
        except (ValueError, OSError):
            pass


def _exit_message(returncode: int) -> str | None:
    if returncode == 0:
        return None
    return {
        -signal.SIGKILL: "The program was killed (it most likely ran out of memory)",
        -signal.SIGXCPU: "CPU time limit exceeded",
        -signal.SIGSEGV: "The program crashed",
        -signal.SIGXFSZ: "The program tried to write too much data",
    }.get(returncode, f"Runner exited with code {returncode}")


def _wait(proc: subprocess.Popen, total: int, kill) -> str | None:
    try:
        return _exit_message(proc.wait(timeout=total))
    except subprocess.TimeoutExpired:
        kill()
        proc.wait()
        return f"Execution exceeded {total}s total limit"


def _run_process(workdir: Path, entrypoint: str) -> str | None:
    ex = settings.execution
    cmd = [sys.executable, "-I", "-S", "-B", str(WORKER_PATH), str(workdir), entrypoint, str(ex.per_test_timeout_sec)]
    proc = subprocess.Popen(
        cmd, cwd=workdir, env=_PROCESS_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        preexec_fn=_limit_resources, start_new_session=True,
    )
    return _wait(proc, ex.total_timeout_sec, lambda: os.killpg(proc.pid, signal.SIGKILL))


def docker_command(workdir: Path, entrypoint: str, image: str, name: str) -> list[str]:
    ex = settings.execution
    mem = f"{ex.memory_limit_mb}m"
    return [
        ex.docker_binary, "run", "--rm", "--name", name,
        "--network", "none",
        "--memory", mem, "--memory-swap", mem, "--cpus", "1", "--pids-limit", "64",
        "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", f"{os.getuid()}:{os.getgid()}",  # same uid as the app so the scratch folder is writable; no host privileges
        "--ulimit", f"fsize={FILE_SIZE_LIMIT}", "--ulimit", "nofile=64", "--ulimit", "core=0",
        "-e", "PYTHONHASHSEED=0", "-e", "PYTHONIOENCODING=utf-8",
        "-v", f"{workdir}:/work:rw", "-v", f"{WORKER_PATH}:/opt/execution_worker.py:ro", "-w", "/work",
        image, "python", "-I", "-S", "-B", "/opt/execution_worker.py", "/work", entrypoint, str(ex.per_test_timeout_sec),
    ]


def _run_docker(workdir: Path, entrypoint: str, image: str) -> str | None:
    ex = settings.execution
    name = f"codepilot-exec-{uuid.uuid4().hex[:10]}"
    proc = subprocess.Popen(docker_command(workdir, entrypoint, image, name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def kill() -> None:
        try:
            _docker("kill", name, timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            pass
        proc.kill()

    return _wait(proc, ex.total_timeout_sec + 5, kill)  # +5s: container start-up


def _read_results(workdir: Path, failure: str | None) -> tuple[dict | None, str | None]:
    result = workdir / RESULT_FILE
    size = result.stat().st_size if result.is_file() else 0
    if size > RESULT_MAX_BYTES:
        return None, "The program produced too much output"
    if size > 0:  # the worker pre-creates an empty file, so an empty file means it never got to write results
        try:
            return json.loads(result.read_text(encoding="utf-8")), None
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None, failure or "Runner produced unreadable output"
    return None, failure or "Runner produced no output"


def _run_process_js(workdir: Path, entrypoint: str) -> str | None:
    """Run the Node worker. Skip RLIMIT_AS — V8 aborts under tight address-space caps."""
    if not shutil.which("node"):
        return "Node.js is not installed on this server (needed for JavaScript tests)."
    ex = settings.execution
    cmd = ["node", "--max-old-space-size=" + str(max(128, ex.memory_limit_mb)),
           str(WORKER_JS_PATH), str(workdir), entrypoint, str(ex.per_test_timeout_sec)]
    proc = subprocess.Popen(
        cmd, cwd=workdir, env=_JS_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return _wait(proc, ex.total_timeout_sec, lambda: os.killpg(proc.pid, signal.SIGKILL))


def _run_java_harness(workdir: Path, entrypoint: str) -> str | None:
    from modules.execution_worker_java import run_java
    return run_java(workdir, entrypoint, settings.execution.per_test_timeout_sec)


def run(
    code: str,
    entrypoint: str,
    calls: list[dict],
    *,
    language: str = "python",
) -> tuple[dict | None, str | None]:
    """Run `code` against `calls` ([{"id", "args"}]) in the active sandbox. Returns (worker payload | None, error).

    language: python | javascript | java. JS/Java always use the restricted process runner
    (the Docker image is Python-only).
    """
    lang = (language or "python").strip().lower()
    if lang == "any":
        lang = "python"

    if lang == "javascript":
        with tempfile.TemporaryDirectory(prefix="exec_js_") as tmp:
            workdir = Path(tmp)
            (workdir / "solution.js").write_text(code, encoding="utf-8")
            (workdir / "calls.json").write_text(json.dumps(calls), encoding="utf-8")
            failure = _run_process_js(workdir, entrypoint)
            return _read_results(workdir, failure)

    if lang == "java":
        with tempfile.TemporaryDirectory(prefix="exec_java_") as tmp:
            workdir = Path(tmp)
            (workdir / "solution.java").write_text(code, encoding="utf-8")
            (workdir / "calls.json").write_text(json.dumps(calls), encoding="utf-8")
            failure = _run_java_harness(workdir, entrypoint)
            return _read_results(workdir, failure)

    info = detect()
    if info.mode == "unavailable":
        return None, info.reason
    with tempfile.TemporaryDirectory(prefix="exec_") as tmp:
        workdir = Path(tmp)
        (workdir / "solution.py").write_text(code, encoding="utf-8")
        (workdir / "calls.json").write_text(json.dumps(calls), encoding="utf-8")
        failure = _run_docker(workdir, entrypoint, info.image) if info.mode == "docker" else _run_process(workdir, entrypoint)
        return _read_results(workdir, failure)
