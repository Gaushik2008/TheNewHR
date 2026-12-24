"""Isolated code execution for practical coding assessments.

Each run gets a fresh temporary directory, a minimal environment, CPU/memory/file
limits, a wall-clock timeout, capped output and a separate process group that is
killed on timeout. When the host permits ``unshare -n`` the process runs with no
network namespace. Production should additionally use a container runtime with
``--network none`` (see docs/CODING_SANDBOX.md).
"""
from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .config import settings

MAX_OUTPUT_BYTES = 64 * 1024

LANGUAGE_SPECS = {
    "python": {"ext": "py", "label": "Python 3"},
    "javascript": {"ext": "js", "label": "JavaScript (Node.js)"},
    "c": {"ext": "c", "label": "C"},
    "cpp": {"ext": "cpp", "label": "C++"},
    "java": {"ext": "java", "label": "Java"},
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
    language: str = ""
    notes: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def _unshare_network() -> bool:
    """Check whether unprivileged network namespace isolation works on this host."""
    if os.getenv("THENEWHR_SANDBOX_NO_UNSHARE"):
        return False
    unshare = shutil.which("unshare")
    if not unshare:
        return False
    try:
        probe = subprocess.run(
            [unshare, "-n", "true"], capture_output=True, timeout=3, check=False
        )
        return probe.returncode == 0
    except Exception:
        return False


def available_languages() -> dict[str, bool]:
    node = shutil.which("node")
    return {
        "python": shutil.which("python3") is not None,
        "javascript": node is not None,
        "c": shutil.which("gcc") is not None,
        "cpp": shutil.which("g++") is not None,
        "java": shutil.which("javac") is not None and shutil.which("java") is not None,
    }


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


def _execute(
    argv: list[str],
    cwd: Path,
    stdin_data: str,
    timeout: float,
    memory_mb: int,
    isolate_network: bool,
    address_space_mb: int | None = None,
) -> ExecutionResult:
    result = ExecutionResult()
    if isolate_network and _unshare_network():
        argv = ["unshare", "-n", "--"] + argv
        result.network_isolated = True
    else:
        result.notes.append(
            "Network namespace isolation is not available on this host; production uses a container with network disabled."
        )
    out_path = cwd / "__stdout"
    err_path = cwd / "__stderr"
    in_path = cwd / "__stdin"
    in_path.write_text(stdin_data or "")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(cwd),
        "TMPDIR": str(cwd),
        "LANG": "C.UTF-8",
    }
    start = time.perf_counter()
    baseline_rss_kb = _current_rss_kb()
    with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f, open(in_path, "rb") as in_f:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdin=in_f,
            stdout=out_f,
            stderr=err_f,
            env=env,
            preexec_fn=_limits(int(timeout) + 1, memory_mb, 2 * 1024 * 1024, address_space_mb),
            close_fds=True,
        )
        timed_out = False
        status = 0
        usage = None
        deadline = start + timeout
        while True:
            pid, status, rusage = os.wait4(proc.pid, os.WNOHANG)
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
                    _, status, rusage = os.wait4(proc.pid, 0)
                    usage = rusage
                except ChildProcessError:
                    pass
                break
            time.sleep(0.01)
    result.runtime_ms = round((time.perf_counter() - start) * 1000, 1)
    if usage is not None:
        # ru_maxrss can include the parent's memory at fork time; subtract the measured baseline.
        result.memory_kb = max(0, int(getattr(usage, "ru_maxrss", 0)) - baseline_rss_kb)
    result.stdout = _read_capped(out_path)
    result.stderr = _read_capped(err_path)
    result.exit_code = os.waitstatus_to_exitcode(status) if status is not None else None
    if timed_out:
        result.status = "timeout"
        result.error = "Execution exceeded the time limit."
        return result
    if result.exit_code == 0:
        result.status = "ok"
    else:
        stderr_lower = (result.stderr or "").lower()
        if any(token in stderr_lower for token in ("memoryerror", "cannot allocate memory", "bad_alloc", "out of memory")):
            result.status = "memory_exceeded"
            result.error = "Execution exceeded the memory limit."
            return result
        if result.exit_code in (-9, 137):
            result.status = "memory_exceeded"
            result.error = "Execution was stopped by the operating system resource limit."
            return result
        result.status = "runtime_error"
        result.error = result.stderr.strip()[:500] or f"Exited with code {result.exit_code}."
    return result


def run_code(
    language: str,
    code: str,
    *,
    stdin: str = "",
    timeout: float | None = None,
    memory_mb: int | None = None,
    isolate_network: bool = True,
) -> ExecutionResult:
    """Compile and run untrusted candidate code with hard limits."""
    language = (language or "").lower().strip()
    if language not in LANGUAGE_SPECS:
        return ExecutionResult(status="rejected", error="Unsupported language.", language=language)
    if not isinstance(code, str) or not code.strip():
        return ExecutionResult(status="rejected", error="No code was submitted.", language=language)
    if len(code) > 100_000:
        return ExecutionResult(status="rejected", error="The code is too long.", language=language)
    timeout = timeout or settings.sandbox_timeout_seconds
    memory_mb = memory_mb or settings.sandbox_memory_mb
    with tempfile.TemporaryDirectory(prefix="thenewhr_sandbox_") as tmp:
        cwd = Path(tmp)
        spec = LANGUAGE_SPECS[language]
        src = cwd / ("Main.java" if language == "java" else f"main.{spec['ext']}")
        src.write_text(code)
        try:
            if language in {"python", "javascript"}:
                argv = ["python3", "-I", str(src)] if language == "python" else ["node", "--max-old-space-size=128", str(src)]
                # Node.js reserves a large virtual address space, so cap its heap through V8
                # and give RLIMIT_AS headroom while keeping the same wall-clock and CPU limits.
                address_space_mb = None if language == "python" else max(memory_mb * 8, 1024)
                result = _execute(argv, cwd, stdin, timeout, memory_mb, isolate_network, address_space_mb)
            elif language == "c":
                compiler = shutil.which("gcc")
                if not compiler:
                    return ExecutionResult(status="unavailable", error="C compiler is not installed.", language=language)
                build = subprocess.run(
                    [compiler, "-O2", "-std=c11", str(src), "-o", str(cwd / "prog")],
                    capture_output=True, text=True, timeout=20, cwd=str(cwd),
                )
                if build.returncode != 0:
                    return ExecutionResult(status="compile_error", stderr=build.stderr[:2000], error="Compilation failed.", language=language)
                result = _execute([str(cwd / "prog")], cwd, stdin, timeout, memory_mb, isolate_network)
            elif language == "cpp":
                compiler = shutil.which("g++")
                if not compiler:
                    return ExecutionResult(status="unavailable", error="C++ compiler is not installed.", language=language)
                build = subprocess.run(
                    [compiler, "-O2", "-std=c++17", str(src), "-o", str(cwd / "prog")],
                    capture_output=True, text=True, timeout=20, cwd=str(cwd),
                )
                if build.returncode != 0:
                    return ExecutionResult(status="compile_error", stderr=build.stderr[:2000], error="Compilation failed.", language=language)
                result = _execute([str(cwd / "prog")], cwd, stdin, timeout, memory_mb, isolate_network)
            else:  # java
                javac = shutil.which("javac")
                java = shutil.which("java")
                if not javac or not java:
                    return ExecutionResult(status="unavailable", error="Java runtime is not installed.", language=language)
                build = subprocess.run([javac, "Main.java"], capture_output=True, text=True, timeout=30, cwd=str(cwd))
                if build.returncode != 0:
                    return ExecutionResult(status="compile_error", stderr=build.stderr[:2000], error="Compilation failed.", language=language)
                result = _execute([java, "-Xmx128m", "-cp", str(cwd), "Main"], cwd, stdin, timeout, memory_mb, isolate_network)
            result.language = language
            return result
        except subprocess.TimeoutExpired:
            return ExecutionResult(status="timeout", error="Compilation exceeded the time limit.", language=language)
        except Exception:
            return ExecutionResult(status="error", error="Execution could not be started.", language=language)
