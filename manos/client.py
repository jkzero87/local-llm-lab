"""Small MCP stdio client that drives the manos server end to end (live test).

Usage: .venv/bin/python client.py [--stop-demo]
Prints each tool call and its result; polls task_status until the task ends.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).resolve().parent
TASK = "Report the line count of every file in data/ and the last 3 commits. Do not modify anything."


def text_of(result) -> str:
    parts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
    structured = getattr(result, "structuredContent", None) or getattr(result, "structured_content", None)
    if structured and not any(parts):
        return json.dumps(structured, indent=2)
    return "\n".join(parts)


async def call(session: ClientSession, name: str, args: dict) -> str:
    out = text_of(await session.call_tool(name, args))
    print(f"\n>>> {name}({json.dumps(args)})\n{out}", flush=True)
    return out


async def main() -> None:
    params = StdioServerParameters(command=str(HERE / ".venv/bin/python"), args=[str(HERE / "server.py")])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()
        print("tools:", [t.name for t in tools.tools], flush=True)

        await call(session, "task_start", {"repo": "/tmp/manos-test", "prompt": "run ls and pwd, then stop"})
        await call(session, "stack_status", {})
        await call(session, "check", {"repo": "es-audit", "command": "git log --oneline -3"})
        await call(session, "check", {"repo": "es-audit", "command": "ls; rm x"})

        started = json.loads(await call(session, "task_start", {"repo": "/home/jkzero/es-audit", "prompt": TASK}))
        task_id = started["task_id"]
        await call(session, "task_start", {"repo": "es-audit", "prompt": "second task while one runs"})
        while True:
            status = json.loads(await call(session, "task_status", {"task_id": task_id}))
            if status["status"] != "running":
                break
            await asyncio.sleep(20)
        await call(session, "task_report", {"task_id": task_id})

        if "--stop-demo" in sys.argv:
            stop = json.loads(await call(session, "task_start", {"repo": "es-audit", "prompt": "List every file under data/ with its size, one bash call per file. Do not modify anything."}))
            await asyncio.sleep(25)
            await call(session, "task_status", {"task_id": stop["task_id"]})
            await call(session, "task_stop", {"task_id": stop["task_id"]})


if __name__ == "__main__":
    asyncio.run(main())
