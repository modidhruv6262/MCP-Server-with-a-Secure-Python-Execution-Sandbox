import os
import json
import sys
from dotenv import load_dotenv
from pathlib import Path
from typing import Any
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_groq import ChatGroq


load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent

GROQ_MODEL = "openai/gpt-oss-20b"

SYSTEM_PROMPT = """You are an AI Developer Assistant connected to a Custom MCP Server with a secure Python execution sandbox.

Rules for tool selection:
- Use `read_file`, `search_code`, `analyze_code`, and `check_api_health` for inspecting workspace files, searching code, static Python analysis, and checking HTTP endpoints.
- Use `execute_python` whenever computation, statistics, CSV/data processing, math, or chart generation (saving `.png` files in the current working directory) is needed.
- Never guess calculation results—compute them with `execute_python`.
- If `execute_python` returns an error (`status != "success"`), carefully read `stderr` and `error_message`, fix the bug in your Python code, and retry.
- Be concise, accurate, and clearly cite any generated files or observed outputs.
"""

def _extract_mcp_text(result: Any) -> str:
    parts = []
    for item in result.content:
        if hasattr(item, "text"):
            parts.append(item.text)
    
    if len(parts) > 0:
        return "\n".join(parts)
    else:
        return str(result)

async def _run_groq_loop(Session: ClientSession, tools: list[Any], user_prompt: str, max_turns: int = 8) -> str:
    api_key = os.getenv("GROQ_API_KEY")
    
    lc_tools = [
        {
            "type" : "function",
            "function" : {
                "name" : t.name,
                "description" : t.description or "",
                "parameters" : t.input_schema or {"type" : "object", "properties" : {}}
            }
        }
        for t in tools
    ]
    
    llm = ChatGroq(model = GROQ_MODEL, temperature = 0.1).bind_tools(lc_tools)
    
    messages: list[Any] = [
        SystemMessage(content = SYSTEM_PROMPT),
        HumanMessage(content = user_prompt)
    ]
    
    for turn in range(1, max_turns + 1):
        response = await llm.ainvoke(messages)
        messages.append(response)
        
        if not response.tool_calls:
            return str(response.content)
        
        for tc in response.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            print(f"  [Turn {turn}] Calling `{tool_name}` with {tool_args}")
            
            mcp_res = await Session.call_tool(tool_name, tool_args)
            output_text = _extract_mcp_text(mcp_res)
            
            messages.append(
                ToolMessage(content=output_text, tool_call_id=tc["id"])
            )
            
    return "Reached maximum tool-calling turns without a final answer."

async def run_agent_task(user_prompt: str, max_turns: int = 8) -> str:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "server.mcp_server"],
        cwd=str(PROJECT_ROOT),
    )
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"Discovered {len(tools)} MCP tools: {[t.name for t in tools]}")
            return await _run_groq_loop(session, tools, user_prompt, max_turns)