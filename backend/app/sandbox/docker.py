"""Send a bounded snapshot to an ephemeral Docker container over stdin."""

import asyncio
import json
from dataclasses import dataclass
from uuid import uuid4

IMAGE = "repopilot-sandbox:6"
OUTPUT_LIMIT = 65536


@dataclass(frozen=True)
class Result:
    status: str
    output: str = ""


def command(name: str) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "-i",
        "--pull=never",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=64",
        "--memory=256m",
        "--memory-swap=256m",
        "--cpus=1",
        "--ulimit",
        "nofile=256:256",
        "--ulimit",
        "core=0:0",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777",
        "--log-driver=none",
        IMAGE,
    ]


async def remove(name: str) -> None:
    try:
        cleanup = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(cleanup.wait(), 5)
        except TimeoutError:
            cleanup.kill()
            await cleanup.wait()
    except OSError:
        pass


async def exchange(proc: asyncio.subprocess.Process, data: bytes) -> Result:
    assert proc.stdin and proc.stdout
    proc.stdin.write(data)
    try:
        await proc.stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    proc.stdin.close()
    output = bytearray()
    while block := await proc.stdout.read(4096):
        output.extend(block)
        if len(output) > OUTPUT_LIMIT:
            return Result("output_limit")
    code = await proc.wait()
    status = {0: "passed", 10: "failed", 11: "test_error", 137: "resource_limit"}.get(
        code, "unavailable"
    )
    tail = output.decode(errors="replace")[-1800:] if code in {10, 11} else ""
    return Result(status, tail)


class DockerRunner:
    async def run(self, files: dict[str, str], test: str | None) -> Result:
        data = json.dumps({"files": files, "test": test}, ensure_ascii=False).encode()
        name = "repopilot-" + uuid4().hex
        try:
            proc = await asyncio.create_subprocess_exec(
                *command(name),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError:
            return Result("unavailable")
        try:
            return await asyncio.wait_for(exchange(proc, data), 30)
        except TimeoutError:
            return Result("timeout")
        except OSError:
            return Result("unavailable")
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await remove(name)
                if proc.stdout:
                    while await proc.stdout.read(8192):
                        pass
                await proc.wait()
