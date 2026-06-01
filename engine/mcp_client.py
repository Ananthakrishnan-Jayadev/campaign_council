"""Minimal stdio client for FastMCP servers.

Each action agent uses `call_mcp_tool(server_script, tool_name, args)` to
spawn its MCP server as a subprocess, do the MCP `initialize` handshake,
invoke `tools/call`, and return the parsed result.

We prefer `fastmcp.Client` if it exposes the API we expect; otherwise we
fall back to a tiny in-house JSON-RPC-over-stdio implementation that talks
to any standards-compliant MCP server. Either way, no other dependency is
introduced.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _abs_server_path(server_script: str) -> str:
    """Resolve a server path relative to the project root."""
    p = Path(server_script)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return str(p)


async def call_mcp_tool(
    server_script: str,
    tool_name: str,
    args: Dict[str, Any],
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Spawn an MCP stdio server, call one tool, return its structured result.

    Returns the tool result dict on success, or {"_error": "..."} on failure
    (subprocess failure, RPC error, parse failure, timeout). Never raises.
    """
    server_path = _abs_server_path(server_script)
    if not os.path.exists(server_path):
        return {"_error": f"MCP server not found: {server_path}"}

    try:
        if sys.platform == "win32":
            # On Windows, asyncio subprocess support (create_subprocess_exec)
            # only exists on the ProactorEventLoop. When the engine runs under
            # uvicorn (or any host that installs a Selector loop), the active
            # loop's subprocess methods raise a bare `NotImplementedError`,
            # which surfaced as "MCP error: NotImplementedError:" for every
            # action agent. Run the stdio call on its own Proactor loop in a
            # worker thread so spawning the server always works.
            return await asyncio.to_thread(
                _run_on_proactor_loop,
                lambda: _stdio_rpc_call(server_path, tool_name, args),
                timeout,
            )

        return await asyncio.wait_for(
            _stdio_rpc_call(server_path, tool_name, args),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        return {"_error": f"MCP call timed out after {timeout}s: {tool_name}"}
    except Exception as e:  # noqa: BLE001 — never let the swarm crash
        return {"_error": f"{type(e).__name__}: {e}"}


def _run_on_proactor_loop(
    coro_factory: Callable[[], Awaitable[Dict[str, Any]]],
    timeout: float,
) -> Dict[str, Any]:
    """Run an awaitable to completion on a fresh Windows ProactorEventLoop.

    Executed inside an `asyncio.to_thread` worker. The coroutine is created
    *inside* this thread (via the factory) so that the subprocess transport is
    bound to the Proactor loop we control, not the host's loop. Raises
    asyncio.TimeoutError on timeout so the caller's existing handler applies.
    """
    loop = asyncio.ProactorEventLoop()  # type: ignore[attr-defined]  # Windows-only
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            asyncio.wait_for(coro_factory(), timeout=timeout)
        )
    finally:
        asyncio.set_event_loop(None)
        loop.close()


# ---------------------------------------------------------------------------
# JSON-RPC over stdio implementation
# ---------------------------------------------------------------------------

async def _stdio_rpc_call(
    server_path: str,
    tool_name: str,
    args: Dict[str, Any],
) -> Dict[str, Any]:
    """Open subprocess, do initialize + tools/call, return content."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        server_path,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(PROJECT_ROOT),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )

    try:
        # 1. initialize
        await _send(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "campaign-council-engine", "version": "0.1"},
            },
        })
        init_resp = await _recv(proc)
        if init_resp.get("error"):
            return {"_error": f"initialize failed: {init_resp['error']}"}

        # 2. notifications/initialized (notification, no id)
        await _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        # 3. tools/call
        await _send(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": args},
        })
        call_resp = await _recv(proc)

        if call_resp.get("error"):
            return {"_error": f"tools/call error: {call_resp['error']}"}

        return _extract_tool_result(call_resp.get("result", {}))
    finally:
        try:
            proc.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            proc.kill()


async def _send(proc: asyncio.subprocess.Process, msg: Dict[str, Any]) -> None:
    assert proc.stdin is not None
    line = json.dumps(msg) + "\n"
    proc.stdin.write(line.encode("utf-8"))
    await proc.stdin.drain()


async def _recv(proc: asyncio.subprocess.Process) -> Dict[str, Any]:
    """Read one JSON-RPC response line, skipping notifications without ids."""
    assert proc.stdout is not None
    while True:
        raw = await proc.stdout.readline()
        if not raw:
            stderr_bytes = await proc.stderr.read() if proc.stderr else b""
            raise RuntimeError(
                f"MCP server closed stdout unexpectedly. stderr: "
                f"{stderr_bytes.decode('utf-8', errors='replace')[:500]}"
            )
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            # Some servers emit log lines before the first RPC; skip them.
            continue
        # Skip server-initiated notifications (no id, has method)
        if "id" not in msg and "method" in msg:
            continue
        return msg


def _extract_tool_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """Unpack the MCP `tools/call` result envelope.

    FastMCP returns content as a list of blocks. Structured tool returns
    typically arrive as a single `text` block whose body is the JSON-serialized
    return value, with a parallel `structuredContent` field. Prefer the
    structured form when present.
    """
    if isinstance(result, dict) and "structuredContent" in result:
        sc = result["structuredContent"]
        # FastMCP wraps scalar returns in {"result": ...}; unwrap if present
        if isinstance(sc, dict) and set(sc.keys()) == {"result"}:
            return sc["result"] if isinstance(sc["result"], dict) else {"value": sc["result"]}
        return sc if isinstance(sc, dict) else {"value": sc}

    content = result.get("content", []) if isinstance(result, dict) else []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text"):
            text = block["text"]
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                return {"value": parsed}
            except json.JSONDecodeError:
                return {"text": text}
    return {"_error": "MCP tool returned no parseable content"}
