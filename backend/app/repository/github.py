"""Acquire public GitHub repositories without checkout or code execution."""

import os
import re
import subprocess
from pathlib import Path

from app.core.exceptions import RepoPilotError, ValidationError


class RepositoryError(RepoPilotError):
    code = "REPOSITORY_ERROR"
    status = 502
    public_message = "Repository acquisition or inspection failed"


def github_url(value: str) -> str:
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/"
        r"([A-Za-z0-9_][A-Za-z0-9_.-]{0,99})/?",
        value,
    )
    if not match:
        raise ValidationError("Expected a public GitHub HTTPS repository URL")
    owner, repo = match.groups()
    repo = repo.removesuffix(".git")
    if repo in {"", ".", ".."}:
        raise ValidationError("Expected a public GitHub HTTPS repository URL")
    return f"https://github.com/{owner}/{repo}.git"


def git(args: list[str], cwd: Path, timeout: int = 30, *, payload: bytes | None = None) -> bytes:
    # Do not inherit credentials, proxy settings, Git configuration or SSH agents.
    env = {
        "PATH": os.defpath,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https:file",
        "GIT_CONFIG_COUNT": "0",
        "LC_ALL": "C",
    }
    try:
        return subprocess.run(
            [
                "git",
                "-c",
                "http.followRedirects=false",
                "-c",
                "credential.helper=",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=cwd,
            env=env,
            input=payload,
            stdin=subprocess.DEVNULL if payload is None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=timeout,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RepositoryError() from exc


def clone(value: str, workspace: Path) -> Path:
    url = github_url(value)
    target = workspace / "repository.git"
    git(
        ["clone", "--bare", "--depth=1", "--no-tags", "--", url, str(target)], workspace, timeout=90
    )
    return target
