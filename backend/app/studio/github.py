"""Unauthenticated public GitHub issue import. Never follow user URLs."""

import re

import httpx
from fastapi import HTTPException


async def issue(url: str):
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9][\w-]{0,38})/([A-Za-z0-9_][A-Za-z0-9_.-]{0,99})/issues/([1-9][0-9]{0,9})/?",
        url,
        re.ASCII,
    )
    if not match:
        raise HTTPException(400, "Use a public github.com/owner/repository/issues/number URL.")
    owner, project, number = match.groups()
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False, trust_env=False) as client:
            r = await client.get(
                f"https://api.github.com/repos/{owner}/{project}/issues/{number}",
                headers={"Accept": "application/vnd.github+json"},
            )
        r.raise_for_status()
        data = r.json()
        if "pull_request" in data or data["number"] != int(number):
            raise ValueError
        text = " ".join((data["title"] + " " + (data.get("body") or "")).split())
        return {
            "url": f"https://github.com/{owner}/{project}",
            "issue": text[:500],
            "shortened": len(text) > 500,
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(
            422, "Cannot load this public issue. Check the URL or enter the issue manually."
        ) from None


def patch_text(files):
    """Create a reviewable patch with context for ordinary text files."""
    from difflib import unified_diff

    lines = []
    for item in files:
        path = item["path"]
        if not re.fullmatch(r"[A-Za-z0-9_.@/-]+", path) or any(
            p in {"", ".", "..", ".git"} for p in path.lower().split("/")
        ):
            return ""
        for line in unified_diff(
            item["before"].splitlines(keepends=True),
            item["after"].splitlines(keepends=True),
            fromfile="a/" + path,
            tofile="b/" + path,
        ):
            lines.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(lines)
