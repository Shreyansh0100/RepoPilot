"""Optional local locators. Only export plain Python files into a private temporary tree."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path


def safe(path):
    return (
        path.endswith((".py", ".pyi"))
        and "\\" not in path
        and all(x and not x.startswith((".", "-")) for x in path.split("/"))
    )


def bounded(cmd, root, timeout):
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(root.parent), "LANG": "en_US.UTF-8"}
    with tempfile.TemporaryFile() as f:
        proc = subprocess.Popen(
            cmd,
            cwd=root,
            env=env,
            stdout=f,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            proc.wait(timeout=timeout)
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        if proc.returncode or f.tell() > 2_000_000:
            return []
        f.seek(0)
        return [json.loads(line) for line in f.readlines()[:500]]


def locate(sources, kind, arg, matches):
    try:
        if kind == "definition":
            import jedi

            verified = []
            for path in dict.fromkeys(p for p, _ in matches[:4]):
                for n in jedi.Script(code=sources[path]).get_names(
                    all_scopes=True, definitions=True
                ):
                    if n.name == arg and (path, n.line) in matches:
                        verified.append((path, n.line))
            return verified, "jedi"
        if kind in {"exact", "structure"}:
            return snapshot(
                sources, kind, arg, matches
            ), "ripgrep" if kind == "exact" else "ast-grep"
    except (
        ImportError,
        OSError,
        ValueError,
        RuntimeError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        subprocess.SubprocessError,
    ):
        pass
    return [], "fallback"


def snapshot(sources, kind, arg, matches):
    exe = shutil.which({"exact": "rg", "structure": "ast-grep"}[kind])
    if not exe or not Path(exe).is_absolute():
        return []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        root.mkdir()
        for path, text in sources.items():
            if safe(path):
                dest = root / path
                dest.parent.mkdir(exist_ok=True, parents=True)
                with dest.open("xb") as f:
                    f.write(text.encode())
        if kind == "exact":
            cmd = [
                exe,
                "--no-config",
                "--no-ignore",
                "--json",
                "--fixed-strings",
                "-m",
                "8",
                "--",
                arg,
                ".",
            ]
        elif kind == "structure":
            cmd = [exe, "run", "--lang", "python", "--json=stream", "--pattern", arg, "."]
        else:
            raise ValueError("unsupported")
        result = []
        for item in bounded(cmd, root, 4):
            if kind == "exact":
                if item.get("type") != "match":
                    continue
                path = item["data"]["path"]["text"]
                line = item["data"]["line_number"]
            elif kind == "structure":
                path = item["file"]
                line = item["range"]["start"]["line"] + 1
            else:
                raise ValueError("unsupported")
            path = path.removeprefix("./")
            if path not in sources or type(line) is not int or not safe(path):
                continue
            lines = sources[path].splitlines()
            if not 1 <= line <= len(lines) or (kind == "exact" and arg not in lines[line - 1]):
                continue
            result.append((path, line))
            if len(result) >= 8:
                break
        return result
