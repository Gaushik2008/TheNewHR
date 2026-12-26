"""Secure code execution for practical coding assessments.

Isolation is mandatory. The default policy is ``strict``: if the host cannot provide
verified isolation, candidate code is not executed at all (``unavailable``) and the
reason is shown to the user. There is no insecure fallback.

On Linux the sandbox uses bubblewrap (``bwrap``) to create:

- a new network namespace (``--unshare-net``), verified by a loopback connect probe;
- separate PID, IPC, UTS and cgroup namespaces;
- a read-only ``/usr``, ``/bin``, ``/lib`` (no ``/etc`` except ``/etc/alternatives``) and a private
  writable directory bound at ``/work``;
- an empty ``/tmp`` tmpfs, no inherited environment and a new session;
- resource limits: process count, CPU seconds, address space, file size, open files and a wall-clock
  timeout that kills the whole process group;
- capped stdout/stderr and automatic cleanup of the temporary directory.

Docker is supported as an alternative runtime (``THENEWHR_SANDBOX_RUNTIME=docker``)
with ``--network none``, a read-only root, memory, CPU and PID limits.
"""
from __future__ import annotations

import glob
import os
import re
import resource
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import httpx

from .config import settings

MAX_OUTPUT_BYTES = 64 * 1024
MAX_CODE_CHARS = 100_000
DOCKER_IMAGE_DEFAULT = "python:3.11-slim"
PROC_LIMIT = int(os.getenv("THENEWHR_SANDBOX_PROC_LIMIT", "64") or 64)

LANGUAGE_SPECS = {
    "python": {"ext": "py", "label": "Python 3", "run": ["python3", "-I"], "compile": None},
    "javascript": {"ext": "js", "label": "JavaScript (Node.js)", "run": ["node", "--max-old-space-size=128"], "compile": None},
    "c": {"ext": "c", "label": "C", "run": None, "compile": ["gcc", "-O2", "-std=c11", "main.c", "-o", "prog"]},
    "cpp": {"ext": "cpp", "label": "C++", "run": None, "compile": ["g++", "-O2", "-std=c++17", "main.cpp", "-o", "prog"]},
    "java": {"ext": "java", "label": "Java", "run": ["java", "-Xmx128m", "-cp", "/work", "Main"],
             "compile": ["javac", "-d", "/work", "Main.java"]},
}


@dataclass
class ExecutionResult:
    status: str = "error"  # ok | runtime_error | compile_error | timeout | memory_exceeded | unavailable | rejected
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    runtime_ms: float = 0.0
    memory_kb: int = 0
    error: str = ""
    network_isolated: bool = False
    filesystem_isolated: bool = False
    language: str = ""
    isolation: str = ""
    notes: list[str] = field(default_factory=list)


def _which_all() -> dict[str, str | None]:
    return {
        "python": shutil.which("python3"),
        "javascript": shutil.which("node"),
        "c": shutil.which("gcc"),
        "cpp": shutil.which("g++"),
        "java": shutil.which("javac") if shutil.which("java") else None,
    }


def _bind_args() -> list[str]:
    args: list[str] = []
    # /etc/alternatives holds only symlinks into /usr (javac, java); the rest of /etc stays hidden.
    # ... and /etc/java-* holds the JDK's own configuration on Debian and Ubuntu.
    for path in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc/alternatives", *sorted(glob.glob("/etc/java-*"))):
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    return args


def _bwrap_prefix(workdir: Path) -> list[str]:
    bwrap = shutil.which("bwrap") or "bwrap"
    return [
        bwrap, "--die-with-parent", "--new-session", "--clearenv",
        "--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
        "--cap-drop", "ALL",
        *_bind_args(),
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--bind", str(workdir), "/work", "--chdir", "/work",
        "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
        "--setenv", "HOME", "/work", "--setenv", "TMPDIR", "/tmp", "--setenv", "LANG", "C.UTF-8",
        "--",
        # Process cap: inside the new user namespace RLIMIT_NPROC counts only sandbox processes.
        "prlimit", f"--nproc={PROC_LIMIT}", "--",
    ]


def _network_probe() -> bool:
    """Start a loopback listener outside the sandbox and prove the sandbox cannot reach it."""
    if not shutil.which("bwrap"):
        return False
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(5)
        port = server.getsockname()[1]
        with tempfile.TemporaryDirectory(prefix="thenewhr_netprobe_") as tmp:
            work = Path(tmp)
            script = work / "probe.py"
            script.write_text(
                "import socket, sys\n"
                f"s=socket.socket(); s.settimeout(2)\n"
                f"try:\n    s.connect(('127.0.0.1',{port})); print('REACHABLE')\nexcept OSError:\n    print('BLOCKED')\n"
            )
            argv = _bwrap_prefix(work) + ["python3", "-I", "/work/probe.py"]
            probe = subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False)
            return probe.returncode == 0 and "BLOCKED" in probe.stdout
    except Exception:
        return False
    finally:
        server.close()


_probe_error = [""]  # why the last isolation probe failed, shown to operators in the status


def _bwrap_works() -> bool:
    if not shutil.which("bwrap"):
        _probe_error[0] = "bubblewrap (bwrap) is not installed."
        return False
    with tempfile.TemporaryDirectory(prefix="thenewhr_bwrap_") as tmp:
        work = Path(tmp)
        try:
            probe = subprocess.run(_bwrap_prefix(work) + ["/bin/sh", "-c", "exit 0"],
                                   capture_output=True, text=True, timeout=10, check=False)
            _probe_error[0] = probe.stderr.strip()[:300]
            return probe.returncode == 0
        except Exception as exc:
            _probe_error[0] = str(exc)[:300]
            return False


def _docker_works() -> bool:
    docker = shutil.which("docker")
    if not docker:
        return False
    try:
        probe = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=8, check=False)
        return probe.returncode == 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def _local_status() -> dict:
    """Verified isolation capabilities for this host. Cached for the process lifetime."""
    runtime = settings.sandbox_runtime
    bwrap_ok = runtime in {"auto", "bwrap"} and _bwrap_works()
    network_ok = bwrap_ok and _network_probe()
    docker_ok = runtime in {"auto", "docker"} and _docker_works()
    if bwrap_ok and network_ok:
        mode, isolated = "bwrap", True
    elif docker_ok:
        mode, isolated = "docker", True
    else:
        mode, isolated = "none", False
    return {
        "runtime_requested": runtime,
        "mode": mode,
        "available": isolated,
        "network_isolated": network_ok,
        "filesystem_isolated": mode in {"bwrap", "docker"},
        "policy": settings.sandbox_policy,
        "fail_closed": settings.sandbox_policy == "strict",
        "detail": (
            "Code execution is explicitly disabled for this deployment."
            if runtime == "none" else
            "bubblewrap with a verified empty network namespace"
            if mode == "bwrap" else
            "docker with --network none"
            if mode == "docker" else
            "No verified isolation runtime is available. Strict policy refuses to execute code. "
            f"Probe: {_probe_error[0] or 'network namespace check failed'}"
        ),
    }


def available_languages() -> dict[str, bool]:
    if settings.judge_url:
        status = isolation_status()
        return {name: bool(status.get("available") and status.get("languages", {}).get(name)) for name in LANGUAGE_SPECS}
    tools = _which_all()
    available = {name: bool(tool) for name, tool in tools.items()}
    if not isolation_status()["available"]:
        return {name: False for name in LANGUAGE_SPECS}
    return available


def _limits(cpu_seconds: int, memory_mb: int, fsize_bytes: int, address_space_mb: int | None = None):
    as_mb = address_space_mb or memory_mb
    def apply():  # pragma: no cover - runs in the child process
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        resource.setrlimit(resource.RLIMIT_AS, (as_mb * 1024 * 1024, as_mb * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_bytes, fsize_bytes))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.setsid()

    return apply


def _current_rss_kb() -> int:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def _read_capped(path: Path) -> str:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_OUTPUT_BYTES + 1)
        text = raw[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
        if len(raw) > MAX_OUTPUT_BYTES:
            text += "\n[output truncated]"
        return text
    except OSError:
        return ""


def _docker_argv(inner: list[str], workdir: Path) -> list[str]:
    docker = shutil.which("docker") or "docker"
    return [
        docker, "run", "--rm", "-i", "--network", "none", "--read-only",
        "--memory", f"{settings.sandbox_memory_mb}m", "--memory-swap", f"{settings.sandbox_memory_mb}m",
        "--cpus", "1", "--pids-limit", "64", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,size=64m,noexec", "-v", f"{workdir}:/work:rw", "-w", "/work",
        "-e", "HOME=/work", "-e", "TMPDIR=/tmp",
        os.getenv("THENEWHR_SANDBOX_IMAGE", DOCKER_IMAGE_DEFAULT),
        *inner,
    ]


def _execute(argv: list[str], cwd: Path, stdin_data: str, timeout: float, memory_mb: int,
             address_space_mb: int | None = None, require_isolation: bool = True) -> ExecutionResult:
    result = ExecutionResult()
    status = isolation_status()
    if require_isolation and not status["available"]:
        result.status = "unavailable"
        result.error = ("Code execution is disabled because verified isolation is unavailable "
                        f"({status['detail']}).")
        result.notes.append(result.error)
        return result
    if status["mode"] == "docker":
        argv = _docker_argv(argv, cwd)
    else:
        argv = _bwrap_prefix(cwd) + argv
    result.network_isolated = bool(status["network_isolated"] or status["mode"] == "docker")
    result.filesystem_isolated = True
    result.isolation = status["mode"]
    out_path = cwd / "__stdout"
    err_path = cwd / "__stderr"
    in_path = cwd / "__stdin"
    in_path.write_text(stdin_data or "")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(cwd), "TMPDIR": str(cwd), "LANG": "C.UTF-8"}
    start = time.perf_counter()
    baseline_rss_kb = _current_rss_kb()
    with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f, open(in_path, "rb") as in_f:
        proc = subprocess.Popen(
            argv, cwd=str(cwd), stdin=in_f, stdout=out_f, stderr=err_f, env=env,
            preexec_fn=_limits(int(timeout) + 1, memory_mb, 2 * 1024 * 1024, address_space_mb),
            close_fds=True,
        )
        timed_out = False
        usage = None
        code = 0
        deadline = start + timeout
        while True:
            pid, code, rusage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                usage = rusage
                break
            if time.perf_counter() > deadline:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    _, code, rusage = os.wait4(proc.pid, 0)
                    usage = rusage
                except ChildProcessError:
                    pass
                break
            time.sleep(0.01)
    result.runtime_ms = round((time.perf_counter() - start) * 1000, 1)
    if usage is not None:
        result.memory_kb = max(0, int(getattr(usage, "ru_maxrss", 0)) - baseline_rss_kb)
    result.stdout = _read_capped(out_path)
    result.stderr = _read_capped(err_path)
    result.exit_code = os.waitstatus_to_exitcode(code) if code is not None else None
    if timed_out:
        result.status = "timeout"
        result.error = "Execution exceeded the time limit."
        return result
    if result.exit_code == 0:
        result.status = "ok"
        return result
    stderr_lower = (result.stderr or "").lower()
    # Word-bounded runtime messages only: a plain substring test read "boom" as an OOM.
    if re.search(r"\b(memoryerror|outofmemoryerror|cannot allocate memory|bad_alloc|out of memory)\b", stderr_lower):
        result.status = "memory_exceeded"
        result.error = "Execution exceeded the memory limit."
        return result
    if result.exit_code in (-9, 137):
        result.status = "memory_exceeded"
        result.error = "Execution was stopped by an operating system resource limit."
        return result
    result.status = "runtime_error"
    result.error = (result.stderr or "").strip()[:500] or f"Exited with code {result.exit_code}."
    return result


def _compile(language: str, cwd: Path) -> ExecutionResult | None:
    spec = LANGUAGE_SPECS[language]
    compile_argv = spec["compile"]
    if not compile_argv:
        return None
    if not isolation_status()["available"]:
        return ExecutionResult(status="unavailable", language=language,
                               error="Code execution is disabled because verified isolation is unavailable.")
    argv = list(compile_argv)
    if language != "java":
        # Only /work exists inside the sandbox namespace.
        argv = [f"/work/{a}" if a.startswith("main.") else ("/work/prog" if a == "prog" else a) for a in argv]
    start = time.perf_counter()
    if isolation_status()["mode"] == "docker":
        built = _docker_argv(argv, cwd)
    else:
        built = _bwrap_prefix(cwd) + argv
    try:
        proc = subprocess.run(built, capture_output=True, text=True, timeout=30, cwd=str(cwd),
                              env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(cwd),
                                   "LANG": "C.UTF-8"})
    except subprocess.TimeoutExpired:
        return ExecutionResult(status="timeout", language=language, error="Compilation exceeded the time limit.")
    if proc.returncode != 0:
        return ExecutionResult(status="compile_error", language=language,
                               stderr=proc.stderr[:2000], error="Compilation failed.",
                               runtime_ms=round((time.perf_counter() - start) * 1000, 1),
                               isolation=isolation_status()["mode"],
                               filesystem_isolated=True, network_isolated=isolation_status()["network_isolated"])
    return None


LANGUAGE_TOOLS = {
    "python": ["python3"],
    "javascript": ["node"],
    "c": ["gcc"],
    "cpp": ["g++"],
    "java": ["javac", "java"],
}


def _tool_present(language: str) -> str:
    for name in LANGUAGE_TOOLS.get(language, []):
        if not shutil.which(name):
            return f"{name} is not installed."
    return ""


def run_code(language: str, code: str, *, stdin: str = "", timeout: float | None = None,
             memory_mb: int | None = None, custom_input: str | None = None) -> ExecutionResult:
    """Run untrusted code in the judge worker when one is configured, otherwise in the local sandbox."""
    if settings.judge_url:
        return _run_remote(language, code, stdin if custom_input is None else custom_input, timeout, memory_mb)
    return _run_local(language, code, stdin=stdin, timeout=timeout, memory_mb=memory_mb, custom_input=custom_input)


def _run_local(language: str, code: str, *, stdin: str = "", timeout: float | None = None,
               memory_mb: int | None = None, custom_input: str | None = None) -> ExecutionResult:
    """Compile and run untrusted code inside verified isolation, or refuse."""
    language = (language or "").lower().strip()
    if language not in LANGUAGE_SPECS:
        return ExecutionResult(status="rejected", error="Unsupported language.", language=language)
    if not isinstance(code, str) or not code.strip():
        return ExecutionResult(status="rejected", error="No code was submitted.", language=language)
    if len(code) > MAX_CODE_CHARS:
        return ExecutionResult(status="rejected", error="The code is too long.", language=language)
    if custom_input is not None:
        stdin = custom_input
    status = isolation_status()
    if settings.coding_disabled or (settings.sandbox_policy == "strict" and not status["available"]):
        return ExecutionResult(
            status="unavailable", language=language, isolation="none",
            error="Code execution is blocked: verified isolation is unavailable. No insecure fallback is used.",
            notes=[status["detail"]],
        )
    missing = _tool_present(language)
    if missing:
        return ExecutionResult(status="unavailable", language=language, error=missing, isolation=status["mode"])
    timeout = timeout or settings.sandbox_timeout_seconds
    memory_mb = memory_mb or settings.sandbox_memory_mb
    with tempfile.TemporaryDirectory(prefix="thenewhr_sandbox_") as tmp:
        cwd = Path(tmp)
        spec = LANGUAGE_SPECS[language]
        src = cwd / ("Main.java" if language == "java" else f"main.{spec['ext']}")
        src.write_text(code)
        compiled = _compile(language, cwd)
        if compiled is not None:
            return compiled
        run_spec = list(spec["run"] or [])
        if language in {"python", "javascript"}:
            run_spec.append(f"/work/{src.name}")
        if language in {"c", "cpp"}:
            run_spec = ["/work/prog"]
        address_space_mb = None if language in {"python", "c", "cpp"} else max(memory_mb * 8, 4096 if language == "java" else 1024)
        result = _execute(run_spec, cwd, stdin, timeout, memory_mb, address_space_mb)
        result.language = language
        return result


def local_summary() -> dict:
    return {**_local_status(), "languages": {name: bool(path) for name, path in _which_all().items()}}


def isolation_summary() -> dict:
    return isolation_status() if settings.judge_url else local_summary()


# ---------------------------------------------------------------------------
# Remote judge worker: the application never executes candidate code itself.
# ---------------------------------------------------------------------------
_remote_cache: dict = {"at": 0.0, "status": None}
_UNREACHABLE = {
    "runtime_requested": "remote_worker", "mode": "none", "available": False, "network_isolated": False,
    "filesystem_isolated": False, "policy": "strict", "fail_closed": True, "languages": {},
}


def _judge_headers() -> dict:
    return {"Authorization": f"Bearer {settings.judge_token}"}


def _remote_status() -> dict:
    """Isolation as verified by the worker itself. Cached for 15 s; unreachable means unavailable."""
    if _remote_cache["status"] is not None and time.monotonic() - _remote_cache["at"] < 15:
        return _remote_cache["status"]
    try:
        response = httpx.get(settings.judge_url + "/status", headers=_judge_headers(), timeout=5)
        response.raise_for_status()
        status = {**response.json(), "mode": "remote_worker:" + str(response.json().get("mode")), "worker": settings.judge_url}
    except Exception as exc:
        status = {**_UNREACHABLE, "detail": f"Judge worker is unreachable ({type(exc).__name__}). Code execution is refused."}
    _remote_cache.update(at=time.monotonic(), status=status)
    return status


def isolation_status() -> dict:
    return _remote_status() if settings.judge_url else _local_status()


def _run_remote(language: str, code: str, stdin: str, timeout: float | None, memory_mb: int | None) -> ExecutionResult:
    payload = {"language": language, "code": code, "stdin": stdin or "", "timeout": timeout, "memory_mb": memory_mb}
    try:
        response = httpx.post(settings.judge_url + "/run", json=payload, headers=_judge_headers(),
                              timeout=(timeout or settings.sandbox_timeout_seconds) + 45)
        response.raise_for_status()
        data = response.json()
        return ExecutionResult(**{k: v for k, v in data.items() if k in ExecutionResult.__dataclass_fields__})
    except Exception as exc:  # fail closed: never fall back to running the code in this process
        _remote_cache["status"] = None
        return ExecutionResult(status="unavailable", language=language, isolation="none",
                               error=f"Code execution is blocked: the judge worker did not answer ({type(exc).__name__}). "
                                     "No insecure fallback is used.")
