"""A narrow, one-shot MCP stdio client for GrepAI. No remote transport or arbitrary tools."""

import json
import os
import selectors
import shutil
import subprocess
import time
from pathlib import Path

VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
LIMIT = 2_000_000


def executable():
    path = shutil.which("grepai")
    if not path or not Path(path).is_absolute():
        raise FileNotFoundError("Install grepai on an absolute PATH")
    return path


def environment(root):
    # Do not inherit model keys, cloud configuration or a remote Ollama host.
    return {
        "HOME": str(root.parent / "home"),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "en_US.UTF-8",
        "OLLAMA_HOST": "http://127.0.0.1:11434",
    }


def decode(result):
    if result.get("isError"):
        raise ValueError("GrepAI tool failed")
    data = result.get("structuredContent")
    if data is None:
        data = json.loads(next(x["text"] for x in result["content"] if x.get("type") == "text"))
    if isinstance(data, dict):
        data = data.get("results", data.get("hits", data.get("items", data.get("result"))))
    if not isinstance(data, list):
        raise TypeError("Unknown search response")
    return data[:20]


def search(root, query, timeout=18):
    return invoke(root, "grepai_search", query, timeout)


def trace(root, kind, symbol, timeout=12):
    if kind not in {"callers", "callees"}:
        raise ValueError("Unsupported trace")
    return invoke(root, "grepai_trace_" + kind, symbol, timeout)


def invoke(root, method, query, timeout):
    if method not in {"grepai_search", "grepai_trace_callers", "grepai_trace_callees"}:
        raise ValueError("Unsupported MCP tool")
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(
        [executable(), "mcp-serve"],
        cwd=root,
        env=environment(root),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    pending = bytearray()
    received = 0
    with selectors.DefaultSelector() as sel:
        try:
            sel.register(proc.stdout, selectors.EVENT_READ)

            def request(method, params, number=None):
                nonlocal received
                msg = {"jsonrpc": "2.0", "method": method, "params": params}
                if number is not None:
                    msg["id"] = number
                raw = json.dumps(msg, ensure_ascii=False).encode() + b"\n"
                if len(raw) > 3500 or proc.stdin.write(raw) != len(raw):
                    raise ValueError("Oversized request")
                if number is None:
                    return
                while True:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("MCP deadline")
                    if b"\n" not in pending:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not sel.select(remaining):
                            raise TimeoutError("MCP deadline")
                        buf = os.read(proc.stdout.fileno(), 65536)
                        received += len(buf)
                        if not buf or received > LIMIT:
                            raise ValueError("Closed or oversized MCP response")
                        pending.extend(buf)
                        continue
                    line, _, rest = pending.partition(b"\n")
                    pending[:] = rest
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if obj.get("jsonrpc") != "2.0":
                        raise ValueError("Invalid JSON-RPC")
                    if "id" not in obj and obj.get("method", "").startswith("notifications/"):
                        continue
                    if obj.get("id") != number or "error" in obj or "method" in obj:
                        raise ValueError("Unexpected MCP reply")
                    return obj["result"]

            init = request(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "repopilot", "version": "19"},
                },
                1,
            )
            if init["protocolVersion"] not in VERSIONS or "tools" not in init["capabilities"]:
                raise ValueError("Unsupported MCP server")
            request("notifications/initialized", {})
            tools = request("tools/list", {}, 2)["tools"]
            tool = next(t for t in tools if t["name"] == method)
            props = tool.get("inputSchema", {}).get("properties", {})
            args = (
                {"query": query[:500], "limit": 20}
                if method == "grepai_search"
                else {"symbol": query[:256]}
            )
            if "compact" in props:
                args["compact"] = True
            if "format" in props:
                args["format"] = "json"
            response = request("tools/call", {"name": method, "arguments": args}, 3)
            if method == "grepai_search":
                return decode(response)
            if response.get("isError"):
                raise ValueError("Trace failed")
            data = response.get("structuredContent")
            if data is None:
                data = json.loads(
                    next(x["text"] for x in response["content"] if x.get("type") == "text")
                )
            return data
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()
