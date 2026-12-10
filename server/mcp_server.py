import json
from mcp.server.mcpserver import MCPServer
from sandbox.runner import is_docker_available
from server.config import *
from server.tools import *

logger = get_logger("server.mcp_server")

mcp = MCPServer("Server-python-sandbox-mcp")

@mcp.tool()
def read_file(path: str, max_lines: int = 500) -> str:
    """Read a file from the authorized workspace"""
    return json.dumps(read_file_impl(path=path, max_lines=max_lines), indent=2)

@mcp.tool()
def search_code(query: str, file_extension: str = "", case_sensitive: bool = False, max_result: int = 50) -> str:
    """Search for text or code patterns INSIDE file contents"""
    return json.dumps(search_code_impl(query, file_extension, case_sensitive, max_result), indent = 2)

@mcp.tool()
def analyze_code(path: str) -> str:
    """Analyze the python code for syntax, style and saftey issues in workspace"""
    return json.dumps(analyze_code_impl(path = path), indent = 2)

@mcp.tool()
def check_api_health(url: str, timeout_seconds: int = 5) -> str:
    """check api health status and latency of endpoint"""
    return json.dumps(check_api_health_impl(url = url, timeout_seconds = timeout_seconds), indent = 2)

@mcp.tool()
def execute_python(code: str, timeout_seconds: int = 15) -> str:
    """Executes the python code safely inside sandbox"""
    return json.dumps(execute_python_impl(code = code, timeout_seconds = timeout_seconds), indent = 2)

@mcp.resource("workspace://files")
def list_workspace_files() -> str:
    """List all files in authorized workspace"""
    files = []
    for item in sorted(workspace_dir.rglob("*")):
        if item.is_file() and not item.name.startswith("_sandbox_"):
            files.append(
                {
                "path" : item.relative_to(workspace_dir).as_posix(),
                "size_bytes" : item.stat().st_size
            })
    
    return json.dumps({"workspace" : str(workspace_dir), "files" : files}, indent = 2)

@mcp.resource("logs://execution")
def get_recent_execution_logs() -> str:
    """Return the most recent 50 lines of execution logs"""
    log_file = log_dir / "mcp_server.log"
    if not log_file.exists():
        return "No execution logs recorder yet"
    return "\n".join(log_file.read_text(encoding = "utf-8", errors = "replace").splitlines()[-50:])


if __name__ == "__main__":
    logger.info("Starting mcp server (workspace = %s)", workspace_dir)
    mcp.run(transport = "stdio")