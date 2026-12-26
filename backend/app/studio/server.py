"""Loopback-only companion server. No API keys are included in the web build."""

import asyncio
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agents.testing_agent import prepare
from app.core.config import get_settings
from app.core.exceptions import RepoPilotError, register_handlers
from app.graph.workflow import run_workflow
from app.investigation.target import Target
from app.llm.factory import create_provider, selected
from app.llm.meter import LiveError
from app.llm.policy import enabled
from app.llm.providers import gemini
from app.llm.resume import Resume
from app.memory.config import MemoryConfig
from app.memory.store import Store, scope_for
from app.repository.github import clone, github_url
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner
from app.studio.demo import ISSUE, Example, fixture
from app.studio.github import issue as public_issue
from app.studio.github import patch_text
from app.studio.operations import CURRENT, Guarded
from app.studio.runtime import BodyLimit, Runtime
from app.validation.__main__ import acceptance, doctor
from app.validation.cases import CASES
from app.validation.replay import REVIEWED

DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


class Job(BaseModel):
    target: Target | None = None
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["gemini", "openai"] | None = None
    source: Literal["demo", "local", "github"] = "demo"
    url: str = Field(default="", max_length=250)
    issue: str = Field(default="", max_length=500)
    sandbox: bool = False
    persist: bool = False
    consent: bool = False
    iterative: bool = False
    semantic: bool = False
    resume: bool = False
    save_public: bool = False
    repairs: int = Field(default=2, ge=0, le=3)

    @field_validator("issue", "url")
    @classmethod
    def clean(cls, value):
        if any(ord(c) < 32 and c not in "\n\r\t" or 0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise ValueError("Invalid text")
        return value


async def execute(job: Job, local: Path, send):
    started = time.monotonic()
    settings = get_settings()
    demo = job.source == "demo"
    with TemporaryDirectory(prefix="pilot-studio-") as tmp:
        if demo:
            repo = await asyncio.to_thread(fixture, Path(tmp))
        elif job.source == "github":
            repo = await asyncio.to_thread(clone, job.url, Path(tmp))
        else:
            repo = local
        google = not demo and selected(job.provider) == "gemini"
        focused = job.source == "github" and not job.sandbox
        idx = await asyncio.to_thread(
            RepositoryIndex,
            repo,
            focus=(job.target.path + " " + job.issue if job.target else job.issue)
            if focused
            else "",
        )
        if google and job.sandbox:
            if idx.truncated or any(
                p not in idx.files or idx.files[p].oid != oid for p, oid in REVIEWED.items()
            ):
                raise LiveError("UPSTREAM", "Reviewed files changed. Docker was not started.")
            if not (await asyncio.to_thread(doctor))["sandbox_image"]:
                raise LiveError("DOCKER", "Start Docker and run verify.sh --full first.")
            idx.files = {p: idx.files[p] for p in REVIEWED}
        scope = scope_for(
            job.url.rstrip("/").removesuffix(".git").lower()
            if job.source == "github"
            else str(repo.resolve())
        )
        provider = Example() if demo else create_provider(settings, job.provider)
        controls = CURRENT.get()
        if controls is not None and not demo:
            provider = Guarded(provider, selected(job.provider), controls)
        folder = Path(__file__).resolve().parents[2] / "storage" / "phase10"
        if google:
            scope = scope_for("gemini:" + scope)
            if job.resume:
                provider = Resume(
                    provider,
                    folder,
                    scope,
                    idx.commit,
                    job.issue.strip(),
                    job.sandbox,
                    job.semantic,
                )
        runner = DockerRunner() if job.sandbox else None
        send({"type": "snapshot", "commit": idx.commit, "files": len(idx.files)})

        async def final_check(result):
            result["acceptance"] = await acceptance(idx, result, runner)

        result = await run_workflow(
            idx,
            ISSUE if demo else job.issue.strip(),
            provider,
            min(2, job.repairs) if job.target else job.repairs,
            settings.llm_context_budget,
            runner,
            iterative=job.iterative,
            search_options={"target": job.target}
            if job.target
            else {
                "encoder": gemini.GeminiEncoder() if job.semantic else None,
                "cache": folder if job.resume else None,
            }
            if job.source == "github" and not job.iterative
            else None,
            store=Store(MemoryConfig()) if job.persist else None,
            scope="studio-demo" if demo else scope,
            notify=send,
            final_check=final_check
            if google and runner and job.issue.strip() == CASES["sample"].issue
            else None,
        )
        files: list[dict[str, str]] = []
        if result.get("diff"):
            _, changes = await asyncio.to_thread(prepare, result, idx)
            for path, new in changes.items():
                original = await asyncio.to_thread(idx.read, path)
                if len(original) + len(new) > 120000 or original.count("\n") > 1800:
                    files.clear()
                    break
                if original != new:
                    files.append({"path": path, "before": original, "after": new})
        send(
            {
                "type": "done",
                "result": {
                    **result,
                    "changes": files,
                    "patch": patch_text(files)
                    if not demo and result["status"] == "proposal_ready"
                    else "",
                    "duration": round(1000 * (time.monotonic() - started)),
                    "id": result.get("run_id") or str(uuid4()),
                },
            }
        )


def create_studio(local: Path, key: str, port: int = 8765, *, hosted: str = "") -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[hosted] if hosted else ["127.0.0.1", "localhost", "testserver"],
    )
    register_handlers(app)
    runtime = Runtime()
    app.state.runtime = runtime
    app.add_middleware(BodyLimit)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid run or request parameters."}, status_code=422)

    @app.middleware("http")
    async def protect(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return response

    async def auth(authorization: str = Header(""), origin: str = Header("")):
        if origin and origin != (f"https://{hosted}" if hosted else f"http://127.0.0.1:{port}"):
            raise HTTPException(403, "Use the local Studio address.")
        if not key or not secrets.compare_digest(
            authorization.encode(), ("Bearer " + key).encode()
        ):
            raise HTTPException(401, "Open Studio again from Terminal.")

    router = APIRouter(prefix="/studio-api", dependencies=[Depends(auth)])

    @router.get("/live")
    async def live():
        return {"status": "live"}

    @router.get("/ready")
    async def ready():
        data = await runtime.ops.readiness()
        return JSONResponse(data, status_code=503 if data["status"] == "not_ready" else 200)

    @router.get("/metrics")
    async def metrics():
        return runtime.snapshot()

    @router.get("/status")
    def status():
        try:
            health = Store(MemoryConfig()).health()
        except RepoPilotError:
            health = {"postgres": "offline", "redis": "unknown"}
        return {
            **health,
            "local": local.name,
            "hosted": bool(hosted),
            "model": get_settings().llm_model,
            "request_limit": get_settings().llm_call_limit,
            "cases": {k: {"url": v.repo, "issue": v.issue} for k, v in CASES.items()},
            "live": enabled(get_settings()),
            "default_provider": selected(),
            "gemini_model": gemini.CHAT,
            "gemini_enabled": gemini.available(),
        }

    @router.get("/runs")
    def runs(offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
        return Store(MemoryConfig()).recent(limit, offset)

    @router.get("/runs/{run_id}")
    def detail(run_id: UUID):
        return Store(MemoryConfig()).detail(run_id)

    @router.get("/activity")
    def activity():
        with Store(MemoryConfig()).connection() as db:
            return db.execute("""
                SELECT (current_date - d) AS day, count(r.id) AS runs,
                    count(r.id) FILTER (WHERE r.status='proposal_ready') AS ready,
                    count(r.id) FILTER (WHERE r.sandbox) AS sandbox,
                    count(r.id) FILTER (WHERE r.recalled>0) AS recalled
                FROM generate_series(0,13) AS d LEFT JOIN rp7.runs r
                  ON r.started_at >= current_date-d AND r.started_at < current_date-d+1
                GROUP BY d ORDER BY d DESC""").fetchall()

    @router.get("/memory")
    def memory():
        with Store(MemoryConfig()).connection() as db:
            return db.execute("""SELECT l.run_id,l.scope,l.paths,l.created_at,r.commit_sha,r.attempts
                FROM rp7.lessons l JOIN rp7.runs r ON r.id=l.run_id
                WHERE l.created_at>now()-interval '30 days' ORDER BY l.created_at DESC LIMIT 100""").fetchall()

    @router.get("/issue")
    async def issue(url: str = Query(max_length=250)):
        return await public_issue(url)

    @router.post("/run")
    async def run(job: Job, idempotency_key: str | None = Header(None)):
        if job.target and (
            job.source != "github"
            or selected(job.provider) != "gemini"
            or job.semantic
            or job.resume
            or job.iterative
        ):
            raise HTTPException(
                400, "Targeted repair requires public GitHub with Gemini and no other search modes."
            )
        if job.iterative and (
            hosted
            or job.source != "github"
            or selected(job.provider) != "gemini"
            or job.semantic
            or job.resume
        ):
            raise HTTPException(
                400,
                "Investigation requires local Studio and public GitHub via Gemini, without resume or reranking.",
            )
        if hosted and (
            job.sandbox
            or job.source == "local"
            or (job.source != "demo" and selected(job.provider) != "gemini")
        ):
            raise HTTPException(
                400, "Hosted Studio only supports demo and static public Gemini runs."
            )
        if (job.semantic or job.resume) and (
            job.source != "github" or selected(job.provider) != "gemini"
        ):
            raise HTTPException(400, "These options require a public Gemini run.")
        if job.source != "demo":
            google = selected(job.provider) == "gemini"
            if google and (
                job.source != "github"
                or (job.persist and not job.save_public)
                or (
                    job.sandbox and job.url.rstrip("/").removesuffix(".git") != CASES["sample"].repo
                )
            ):
                raise HTTPException(
                    400,
                    "Use public GitHub with explicit history consent. Docker requires the reviewed PyPA sample.",
                )
            allowed = gemini.available() if google else enabled(get_settings())
            if not job.consent or not job.issue.strip() or not allowed:
                raise HTTPException(400, "Live access, an issue and explicit consent are required.")
            if job.source == "github":
                github_url(job.url)
        return runtime.response(job, execute, local, idempotency_key)

    app.include_router(router)
    if DIST.is_dir():
        app.mount("/studio", StaticFiles(directory=DIST, html=True))
    return app
