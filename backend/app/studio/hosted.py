"""Single-operator HTTPS deployment. Separate from local key-based startup."""

import base64
import hashlib
import os
import re
import secrets
from pathlib import Path
from time import monotonic
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from app.llm.providers import gemini
from app.studio.server import create_studio
from app.studio.showcase import showcase

SESSION = "__Host-pilot"
FLOW = "__Host-flow"


async def identity(client_id, secret, code, verifier, callback):
    async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
        response = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": client_id,
                "client_secret": secret,
                "code": code,
                "redirect_uri": callback,
                "code_verifier": verifier,
            },
        )
        response.raise_for_status()
        token = response.json()["access_token"]
        user = await client.get(
            "https://api.github.com/user", headers={"Authorization": f"Bearer {token}"}
        )
        user.raise_for_status()
        return str(user.json()["id"])


def application():
    host = os.environ["RP10_DOMAIN"]
    client_id = os.environ["RP10_CLIENT_ID"]
    secret = os.environ["RP10_CLIENT_SECRET"]
    operator = os.environ["RP10_GITHUB_ID"]
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9.-]+[a-z0-9]", host)
        or not operator.isdecimal()
        or not secret
        or not client_id
    ):
        raise ValueError("Check the deployment settings.")
    if os.environ.get("RP10_GEMINI_FREE_CONFIRMED") == "yes":
        gemini.activate(os.environ["RP10_GOOGLE_KEY"])
    key = secrets.token_urlsafe(40)
    origin = "https://" + host
    callback = origin + "/oauth/callback"
    pending = {}
    sessions = {}
    web = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    studio = create_studio(Path("/srv"), key, hosted=host)

    @web.middleware("http")
    async def gate(request: Request, call_next):
        now = monotonic()
        for table in (pending, sessions):
            for k in list(table):
                if table[k][0] <= now:
                    del table[k]
        path = request.url.path
        deny = PlainTextResponse("Access denied", 403)
        if request.headers.get("host") != host:
            return deny
        if request.method not in {"GET", "HEAD"} and request.headers.get("origin") != origin:
            return deny
        if path == "/showcase":
            if request.method not in {"GET", "HEAD"}:
                return deny
            return showcase(request.method == "HEAD")
        if path in {"/login", "/oauth/callback"} and request.method != "GET":
            return deny
        sid = request.cookies.get(SESSION, "")
        if path == "/login":
            if len(pending) >= 256:
                return PlainTextResponse("Try later", 429)
            flow, state, verifier = (secrets.token_urlsafe(40) for _ in range(3))
            pending[flow] = (now + 300, state, verifier)
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            params = urlencode(
                {
                    "client_id": client_id,
                    "redirect_uri": callback,
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "scope": "",
                }
            )
            reply = RedirectResponse("https://github.com/login/oauth/authorize?" + params, 303)
            reply.set_cookie(FLOW, flow, secure=True, httponly=True, samesite="lax", max_age=300)
        elif path == "/oauth/callback":
            flow = pending.pop(request.cookies.get(FLOW, ""), None)
            code = request.query_params.get("code")
            if (
                not flow
                or not code
                or not secrets.compare_digest(
                    flow[1].encode(), request.query_params.get("state", "").encode()
                )
            ):
                return deny
            try:
                owner = await identity(client_id, secret, code, flow[2], callback)
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                return deny
            if owner != operator:
                return deny
            sid = secrets.token_urlsafe(40)
            sessions.clear()
            sessions[sid] = (now + 3600,)
            reply = RedirectResponse("/studio/", 303)
            reply.delete_cookie(FLOW, secure=True, httponly=True, samesite="lax")
            reply.set_cookie(SESSION, sid, secure=True, httponly=True, samesite="lax", max_age=3600)
        elif path == "/logout" and request.method == "POST":
            sessions.pop(sid, None)
            reply = PlainTextResponse("Signed out. Visit /login to start again.")
            reply.delete_cookie(SESSION, secure=True, httponly=True, samesite="lax")
        elif sid not in sessions:
            if path.startswith("/studio-api/"):
                return PlainTextResponse("Sign in", 401)
            reply = RedirectResponse("/login", 303)
        elif path == "/":
            reply = RedirectResponse("/studio/", 303)
        else:
            request.scope["headers"] = [
                (k, v) for k, v in request.scope["headers"] if k.lower() != b"authorization"
            ] + [(b"authorization", b"Bearer " + key.encode())]
            reply = await call_next(request)
        return reply

    @web.middleware("http")
    async def protect(request: Request, call_next):
        reply = await call_next(request)
        reply.headers["Strict-Transport-Security"] = "max-age=86400"
        reply.headers["X-Content-Type-Options"] = "nosniff"
        reply.headers["X-Frame-Options"] = "DENY"
        reply.headers["Cache-Control"] = "no-store"
        reply.headers["Referrer-Policy"] = "no-referrer"
        return reply

    web.mount("/", studio)
    return web
