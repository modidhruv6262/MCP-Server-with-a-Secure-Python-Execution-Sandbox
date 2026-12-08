from __future__ import annotations

import logging
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

project_root = Path(__file__).resolve().parent.parent

workspace_dir = (project_root / "workspace").resolve()
log_dir = (project_root / "logs").resolve()
workspace_dir.mkdir(parents=True, exist_ok=True)
log_dir.mkdir(parents=True, exist_ok=True)

sandbox_backend = os.getenv("sandbox_backend", "auto").lower()
sandbox_docker_image = os.getenv("sandbox_docker_image", "mcp-python-sandbox:latest")
sandbox_timeout_seconds = int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "15"))
sandbox_memory_limit = os.getenv("SANDBOX_MEMORY_LIMIT", "256m")
sandbox_cpu_limit = os.getenv("SANDBOX_CPU_LIMIT", "0.5")
sandbox_pids_limit = int(os.getenv("SANDBOX_PIDS_LIMIT", "64"))
max_output_chars = 12_000

permitted_libraries = [
    "math", "statistics", "random", "json", "csv", "datetime", "collections", "itertools", "functools", "re", "pathlib", "numpy", "pandas", "matplotlib", "scipy"
]

def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    format = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    
    fh = logging.FileHandler(log_dir / "mcp_server.log", encoding="utf-8")
    fh.setFormatter(format)
    logger.addHandler(fh)
    
    sh = logging.StreamHandler()
    sh.setFormatter(format)
    logger.addHandler(sh)
    return logger