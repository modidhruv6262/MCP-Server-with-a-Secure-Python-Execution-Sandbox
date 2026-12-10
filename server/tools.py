import ast
import re
import time
from typing import Any
import httpx
from sandbox.runner import execute_python_code
from server.config import get_logger, max_output_chars, workspace_dir
from server.validators import ValidationError, resolve_workspace_path

logger = get_logger("server.tools")

def read_file_impl(path: str, max_lines:int = 500) -> dict[str, Any]:
    logger.info("Tool read_file called: path=%s, max_lines=%s", path, max_lines)
    try:
        if max_lines > 1 and max_lines < 5000:
                raise ValidationError("lines must be betweeen 1 and 5000")
            
        target = resolve_workspace_path(path, must_exist = True)
        if not target.is_file():
            raise ValidationError(f"{path} is not a file")
        
        lines = target.read_text(encoding = "utf-8", errors = "replace").splitlines()
        truncated = len(lines) > max_lines
        content = "\n".join((lines[:max_lines]))
        
        if len(content) > max_output_chars:
            content = content[:max_output_chars] + "\n..[truncated]"
            truncated = True
                
        return{
            "status" : "success",
            "path" : str(target.relative_to(workspace_dir)).replace("\\", "/"),
            "total_lines" : len(lines),
            "truncated" : truncated,
            "content" : content
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}
    except Exception as e:
        logger.exception("read file error")
        return {"status": "error", "error": f"Failed to read file: {e}"}
    
def search_code_impl(query: str, file_extension: str = "", case_sensitive: bool = False, max_results: int = 50) -> dict[str, Any]:
    logger.info("Tool search_code called: query=%r, ext=%r", query, file_extension)
    try:
        if not query or not query.strip():
            raise ValidationError("query must be a non-empty string.")
        if max_results < 1 or max_results > 200:
            raise ValidationError("max_results must be between 1 and 200.")

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query, flags)
        except re.error:
            pattern = re.compile(re.escape(query), flags)

        ext = file_extension.strip().lower()
        if ext and not ext.startswith("."):
            ext = f".{ext}"

        matches: list[dict[str, Any]] = []
        for file_path in sorted(workspace_dir.rglob("*")):
            if not file_path.is_file() or file_path.name.startswith("_sandbox_"):
                continue
            if ext and file_path.suffix.lower() != ext:
                continue

            rel_path = str(file_path.relative_to(workspace_dir)).replace("\\", "/")
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for line_no, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    matches.append({"file": rel_path, "line": line_no, "text": line.strip()[:200]})
                    if len(matches) >= max_results:
                        return {
                            "status": "success",
                            "query": query,
                            "match_count": len(matches),
                            "truncated": True,
                            "matches": matches,
                        }

        return {
            "status": "success",
            "query": query,
            "match_count": len(matches),
            "truncated": False,
            "matches": matches,
        }
    except ValidationError as exc:
        return {"status": "error", "error": str(exc)}
    except Exception as exc:
        logger.exception("search_code error")
        return {"status": "error", "error": f"Search failed: {exc}"}


def analyze_code_impl(path: str) -> dict[str, Any]:
    logger.info("Tool analyze_code called: path=%s", path)
    try:
        target = resolve_workspace_path(path, must_exist=True)
        if not target.is_file() or target.suffix.lower() != ".py":
            raise ValidationError("analyze_code only supports existing .py files.")

        source = target.read_text(encoding="utf-8", errors="replace")
        issues: list[dict[str, Any]] = []

        try:
            tree = ast.parse(source, filename=target.name)
        except SyntaxError as exc:
            return {
                "status": "success",
                "path": str(target.relative_to(workspace_dir)).replace("\\", "/"),
                "syntax_valid": False,
                "issues": [{"severity": "error", "line": exc.lineno or 1, "type": "SyntaxError", "message": exc.msg}],
            }

        imported: dict[str, int] = {}
        used: set[str] = set()
        functions = classes = 0

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported[alias.asname or alias.name.split(".")[0]] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        imported[alias.asname or alias.name] = node.lineno
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                used.add(node.id)
            elif isinstance(node, ast.FunctionDef):
                functions += 1
                if not ast.get_docstring(node):
                    issues.append({"severity": "info", "line": node.lineno, "type": "MissingDocstring", "message": f"Function '{node.name}' is missing a docstring."})
                for d in node.args.defaults + node.args.kw_defaults:
                    if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                        issues.append({"severity": "warning", "line": node.lineno, "type": "MutableDefaultArg", "message": f"Function '{node.name}' uses a mutable default argument."})
            elif isinstance(node, ast.ClassDef):
                classes += 1
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                issues.append({"severity": "warning", "line": node.lineno, "type": "BareExcept", "message": "Bare 'except:' catches SystemExit and KeyboardInterrupt."})
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                    issues.append({"severity": "high", "line": node.lineno, "type": "DangerousCall", "message": f"Avoid using '{node.func.id}()' on untrusted input."})

        for name, lineno in imported.items():
            if name not in used:
                issues.append({"severity": "warning", "line": lineno, "type": "UnusedImport", "message": f"Imported name '{name}' appears unused."})

        issues.sort(key=lambda x: x["line"])
        return {
            "status": "success",
            "path": str(target.relative_to(workspace_dir)).replace("\\", "/"),
            "syntax_valid": True,
            "issue_count": len(issues),
            "issues": issues,
            "summary": {"lines": len(source.splitlines()), "functions": functions, "classes": classes, "imports": len(imported)},
        }
    except ValidationError as exc:
        return {"status": "error", "error": str(exc)}
    except Exception as exc:
        logger.exception("analyze_code error")
        return {"status": "error", "error": f"Analysis failed: {exc}"}


def check_api_health_impl(url: str, timeout_seconds: int = 5) -> dict[str, Any]:
    logger.info("Tool check_api_health called: url=%s", url)
    try:
        cleaned = (url or "").strip()
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValidationError("url must start with 'http://' or 'https://'.")
        if timeout_seconds < 1 or timeout_seconds > 30:
            raise ValidationError("timeout_seconds must be between 1 and 30.")

        start = time.perf_counter()
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
            resp = client.get(cleaned)
        ms = int((time.perf_counter() - start) * 1000)

        return {
            "status": "healthy" if 200 <= resp.status_code < 400 else "unhealthy",
            "url": cleaned,
            "http_status": resp.status_code,
            "latency_ms": ms,
            "content_type": resp.headers.get("content-type", ""),
            "response_preview": resp.text[:400],
        }
    except ValidationError as exc:
        return {"status": "error", "error": str(exc)}
    except httpx.HTTPError as exc:
        return {"status": "unreachable", "url": url, "error": str(exc)}


def execute_python_impl(code: str, timeout_seconds: int = 15) -> dict[str, Any]:
    logger.info("Tool execute_python called: code_length=%d", len(code or ""))
    if timeout_seconds < 1 or timeout_seconds > 60:
        return {"status": "error", "error": "timeout_seconds must be between 1 and 60."}
    result = execute_python_code(code=code, timeout_seconds=timeout_seconds)
    logger.info("execute_python finished: status=%s, backend=%s, time_ms=%s", result.status, result.backend, result.execution_time_ms)
    return result.to_dict()