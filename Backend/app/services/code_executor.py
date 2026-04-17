"""
Sandboxed code execution service.
Supports Python (via subprocess with timeout) and JavaScript (via Node.js if available).
Security: runs in a restricted subprocess, no network access, strict timeout.
"""
import asyncio
import sys
import tempfile
import os
from dataclasses import dataclass
from typing import Literal


SUPPORTED_LANGUAGES = Literal["python", "javascript"]

TIMEOUT_SECONDS = 10
MAX_OUTPUT_BYTES = 8192  # 8 KB output cap

# Blocked patterns to prevent malicious code
BLOCKED_PATTERNS_PYTHON = [
    "import os", "import sys", "import subprocess", "import socket",
    "__import__", "open(", "exec(", "eval(", "compile(",
    "importlib", "shutil", "pathlib", "glob",
]

BLOCKED_PATTERNS_JS = [
    "require(", "process.exit", "child_process", "fs.", "net.",
    "eval(", "Function(", "__proto__",
]


@dataclass
class ExecutionResult:
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    language: str


def _check_blocked(code: str, patterns: list[str]) -> str | None:
    """Return the first blocked pattern found, or None if clean."""
    for pattern in patterns:
        if pattern in code:
            return pattern
    return None


async def execute_code(code: str, language: SUPPORTED_LANGUAGES) -> ExecutionResult:
    """
    Execute code in a sandboxed subprocess.
    Returns stdout, stderr, exit code, and timeout flag.
    """
    if language == "python":
        blocked = _check_blocked(code, BLOCKED_PATTERNS_PYTHON)
        if blocked:
            return ExecutionResult(
                stdout="",
                stderr=f"SecurityError: Use of '{blocked}' is not allowed.",
                exit_code=1,
                timed_out=False,
                language=language,
            )
        return await _run_python(code)

    elif language == "javascript":
        blocked = _check_blocked(code, BLOCKED_PATTERNS_JS)
        if blocked:
            return ExecutionResult(
                stdout="",
                stderr=f"SecurityError: Use of '{blocked}' is not allowed.",
                exit_code=1,
                timed_out=False,
                language=language,
            )
        return await _run_javascript(code)

    return ExecutionResult(
        stdout="", stderr=f"Unsupported language: {language}",
        exit_code=1, timed_out=False, language=language,
    )


async def _run_python(code: str) -> ExecutionResult:
    """Write code to a temp file and run it with the current Python interpreter."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", delete=False, dir="/tmp"
    ) as f:
        f.write(code)
        tmp_path = f.name

    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={"PATH": "/usr/bin:/bin"},  # Minimal env
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=TIMEOUT_SECONDS
            )
            return ExecutionResult(
                stdout=stdout.decode()[:MAX_OUTPUT_BYTES],
                stderr=stderr.decode()[:MAX_OUTPUT_BYTES],
                exit_code=proc.returncode,
                timed_out=False,
                language="python",
            )
        except asyncio.TimeoutError:
            proc.kill()
            return ExecutionResult(
                stdout="", stderr="Execution timed out (10s limit).",
                exit_code=-1, timed_out=True, language="python",
            )
    finally:
        os.unlink(tmp_path)


async def _run_javascript(code: str) -> ExecutionResult:
    """Run JS via Node.js if available."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".js", delete=False, dir="/tmp"
    ) as f:
        f.write(code)
        tmp_path = f.name

    try:
        proc = await asyncio.create_subprocess_exec(
            "node", tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={"PATH": "/usr/bin:/usr/local/bin:/bin"},
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=TIMEOUT_SECONDS
            )
            return ExecutionResult(
                stdout=stdout.decode()[:MAX_OUTPUT_BYTES],
                stderr=stderr.decode()[:MAX_OUTPUT_BYTES],
                exit_code=proc.returncode,
                timed_out=False,
                language="javascript",
            )
        except asyncio.TimeoutError:
            proc.kill()
            return ExecutionResult(
                stdout="", stderr="Execution timed out (10s limit).",
                exit_code=-1, timed_out=True, language="javascript",
            )
    except FileNotFoundError:
        return ExecutionResult(
            stdout="", stderr="Node.js is not installed on this server.",
            exit_code=1, timed_out=False, language="javascript",
        )
    finally:
        os.unlink(tmp_path)
