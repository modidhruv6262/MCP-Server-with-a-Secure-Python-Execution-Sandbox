import ast
import os
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from server.config import (
    get_logger, max_output_chars, sandbox_backend, sandbox_cpu_limit, sandbox_docker_image,
    sandbox_memory_limit, sandbox_pids_limit, sandbox_timeout_seconds, workspace_dir
)

logger = get_logger("sandbox.runner")

forbidden_modules = {
    "subprocess", "http", "socket", "urllib", "urllib3", "requests",
    "httpx", "aiohttp", "ftplib", "smtplib", "ctypes", "multiprocessing",
    "pty", "winreg", "webbrowser", "pip"
}
forbidden_builtins = {"exec", "eval", "compile", "__import__"}

@dataclass
class SandboxResult:
    status: str
    backend: str
    exit_code: int
    stdout: str
    stderr: str
    execution_time_ms: int
    generated_files: list[str] = field(default_factory=list)
    error_message: str | None = None
    
    def to_dict(self) -> dict:
        return self.__dict__.copy()
    
def _truncate(text: str) -> str:
    if len(text) <= max_output_chars:
        return text
    else:
        return text[:max_output_chars] + "\n... [truncated]"
    
def _snapshot_workspace() -> dict[str, float]:
    return {
        str(p.relative_to(workspace_dir)).replace("\\", "/"): p.stat().st_mtime
        for p in workspace_dir.rglob("*")
        if p.is_file() and not p.name.startswith("_sandbox_")
    }


def _diff_workspace(before: dict[str, float]) -> list[str]:
    after = _snapshot_workspace()
    return sorted(k for k, v in after.items() if k not in before or v > before[k])

def _check_ast_policy(code: str) -> str | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None  # Let Python report the SyntaxError naturally

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in forbidden_modules:
                    return f"Blocked import '{alias.name}' is not permitted."
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in forbidden_modules:
                return f"Blocked import from '{node.module}' is not permitted."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in forbidden_builtins:
                return f"Blocked builtin '{node.func.id}()' is not permitted."
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "os"
                and node.func.attr in {"system", "popen", "fork", "kill"}
            ):
                return f"Blocked call 'os.{node.func.attr}()' is not permitted."
    return None

def is_docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        info = subprocess.run(["docker", "info"], capture_output=True, timeout=5)
        if info.returncode != 0:
            return False
        img = subprocess.run(["docker", "image", "inspect", sandbox_docker_image], capture_output=True, timeout=5)
        return img.returncode == 0
    except Exception:
        return False


def _run_in_docker(script_name: str, timeout: int, before: dict[str, float]) -> SandboxResult:
    cname = f"mcp-sandbox-{uuid.uuid4().hex[:10]}"
    cmd = [
        "docker", "run", "--rm", "--name", cname,
        "--network=none",
        f"--memory={sandbox_memory_limit}",
        f"--cpus={sandbox_cpu_limit}",
        f"--pids-limit={sandbox_pids_limit}",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "-e", "MPLBACKEND=Agg",
        "-v", f"{workspace_dir}:/workspace:rw",
        "-w", "/workspace",
        sandbox_docker_image,
        "python3", "-I", f"/workspace/{script_name}"
    ]
    start = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        ms = int((time.perf_counter() - start) * 1000)
        return SandboxResult(
            status="success" if proc.returncode == 0 else "error",
            backend="docker",
            exit_code=proc.returncode,
            stdout=_truncate(proc.stdout),
            stderr=_truncate(proc.stderr),
            execution_time_ms=ms,
            generated_files=_diff_workspace(before),
            error_message=None if proc.returncode == 0 else "Non-zero exit code."
        )
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
        return SandboxResult("timeout", "docker", -1, "", "", timeout * 1000, error_message=f"Timed out after {timeout}s.")


def _run_in_subprocess(code: str, script_path: Path, timeout: int, before: dict[str, float]) -> SandboxResult:
    if violation := _check_ast_policy(code):
        return SandboxResult("blocked", "restricted_subprocess", -1, "", violation, 0, error_message=violation)

    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "TEMP": str(workspace_dir),
        "TMP": str(workspace_dir),
        "MPLBACKEND": "Agg",
        "PYTHONIOENCODING": "utf-8"
    }
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(script_path)],
            cwd=str(workspace_dir), env=safe_env,
            capture_output=True, text=True, timeout=timeout
        )
        ms = int((time.perf_counter() - start) * 1000)
        return SandboxResult(
            status="success" if proc.returncode == 0 else "error",
            backend="restricted_subprocess",
            exit_code=proc.returncode,
            stdout=_truncate(proc.stdout),
            stderr=_truncate(proc.stderr),
            execution_time_ms=ms,
            generated_files=_diff_workspace(before),
            error_message=None if proc.returncode == 0 else "Non-zero exit code."
        )
    except subprocess.TimeoutExpired:
        return SandboxResult("timeout", "restricted_subprocess", -1, "", "", timeout * 1000, error_message=f"Timed out after {timeout}s.")


def execute_python_code(code: str, timeout_seconds: int | None = None) -> SandboxResult:
    if not code or not code.strip():
        return SandboxResult("error", "none", -1, "", "Code must not be empty.", 0, error_message="Empty code.")

    timeout = max(1, min(timeout_seconds or sandbox_timeout_seconds, 60))
    run_id = uuid.uuid4().hex[:12]
    script_name = f"_sandbox_{run_id}.py"
    script_path = workspace_dir / script_name
    before = _snapshot_workspace()

    try:
        script_path.write_text("import os\nos.environ.setdefault('MPLBACKEND', 'Agg')\n" + code, encoding="utf-8")
        use_docker = sandbox_backend == "docker" or (sandbox_backend == "auto" and is_docker_available())
        if use_docker:
            return _run_in_docker(script_name, timeout, before)
        return _run_in_subprocess(code, script_path, timeout, before)
    finally:
        if script_path.exists():
            script_path.unlink(missing_ok=True)