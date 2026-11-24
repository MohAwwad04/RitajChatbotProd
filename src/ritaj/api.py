"""FastAPI orchestrator — the HTTP boundary for the assistant.

Routes group into three surfaces:
  • Student portal  — GET / serves the React SPA; POST /chat[/stream] answer it.
  • Admin dashboard — GET /admin is the operator console (3D + process view and a
    calibration tab); /admin/* powers it (viz data, evals, config, training).
  • /health.

Run:  uvicorn ritaj.api:app --reload --app-dir src
"""

import json
import logging
import re
import secrets as _secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import (
    adminauth, answer_checks, bodylimit, bootstrap, budget, calendar, chatlog, citations, config,
    corpus, egress, errors, evaluation, followup, generate, grounding, guardrails, ingest, links, llm,
    navigation, product_info, ratelimit, readiness, redact, runtime_config, source_policy,
    timing, vectorstore, viz,
)
from .config import settings
from .generate import answer, answer_stream, repair
from .retrieve import query_language, retrieve, trace

log = logging.getLogger("ritaj.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Bind the port first; initialize behind it.

    Uvicorn starts accepting connections as soon as this yields, so /live answers
    within milliseconds of the process starting. Loading the embedder, opening
    the corpus and warming retrieval all happen on a background thread, and chat
    reports INITIALIZING until they finish. The previous arrangement — a full
    index build ahead of `exec uvicorn` — meant nothing listened on the port for
    minutes, which is what Hugging Face eventually killed as unhealthy.
    """
    problems = config.check_production_config()
    if problems:
        # Fail closed. A misconfigured production deployment must not start and
        # look healthy; that is how an open /admin or a wildcard CORS ships.
        for problem in problems:
            log.critical("production configuration error: %s", problem)
        raise RuntimeError(
            "refusing to start in production with: " + "; ".join(problems)
        )
    readiness.mark("listening")
    if settings.startup_init:
        readiness.start_background_init(bootstrap.initialize)
    yield


app = FastAPI(title="Ritaj Assistant", version="0.1.0", lifespan=lifespan)

# --- Middleware ordering ------------------------------------------------------
# Starlette builds the stack so that the LAST middleware added is the OUTERMOST.
# The order below is therefore, from outside in:
#
#     CORS  ->  request context  ->  body size limit  ->  application
#
# CORS must be outermost so that *every* response carries the headers — including
# the 413 from the body limiter and the 429 from rate limiting. With CORS inside,
# a browser reports those as an opaque CORS failure and the client can neither
# display the reason nor honour Retry-After.
#
# The body limiter is innermost of the three because it is the only one that
# needs to sit on the receive channel, and nothing outside it reads the body.

app.add_middleware(bodylimit.BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Attach a request id and log the outcome without the content.

    The id is the join key between what a student can quote ("it said
    LLM_UNAVAILABLE, request 3f2a…") and the protected log line that holds the
    provider's actual error. It is echoed in the response header and in the SSE
    `done` event.

    Body size is enforced one layer in (bodylimit.py), on the bytes themselves —
    a `Content-Length` check here would be skipped entirely by a chunked request.
    """
    request_id = _secrets.token_hex(8)
    request.state.request_id = request_id

    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    if request.url.path.endswith("/chat") or request.url.path.endswith("/chat/stream"):
        log.info(
            "chat request_id=%s status=%s ms=%.0f client_ip=%s",
            request_id, response.status_code, (time.monotonic() - started) * 1000,
            redact.ip(ratelimit.client_ip(request)),
        )
    return response


# The chat endpoints are called cross-origin by the Chrome extension (origin
# chrome-extension://<id>) and by the deployed web portal. No cookies or
# credentials are used, but the endpoint spends metered LLM quota, so production
# takes an explicit allowlist (config.allowed_origins) rather than a wildcard
# that lets any site on the internet bill this account. Development still
# resolves to "*" so unpacked extensions — whose origin changes on each reload —
# keep working.
#
# Added last, so it wraps everything above.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.allowed_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)


def _supplied_token(request: Request) -> str:
    """Pull the admin credential from `X-Admin-Token` or `Authorization: Bearer`."""
    supplied = request.headers.get("x-admin-token", "")
    auth = request.headers.get("authorization", "")
    if not supplied and auth.lower().startswith("bearer "):
        supplied = auth[7:]
    return supplied


def require_admin(request: Request) -> None:
    """Gate for every /admin/* API route.

    Three modes, in priority order:
      1. ADMIN_USERS set → per-user login: the caller must present a valid
         session token (from POST /admin/login) as `X-Admin-Token` or Bearer.
      2. else ADMIN_TOKEN set → legacy single shared token.
      3. else open — local development only.
    """
    if adminauth.load_users():
        if adminauth.verify_session(_supplied_token(request)):
            return
        raise HTTPException(status_code=401, detail="admin login required")

    token = settings.admin_token
    if not token:
        return
    if not _secrets.compare_digest(_supplied_token(request), token):
        raise HTTPException(status_code=401, detail="admin token required")


_ADMIN = [Depends(require_admin)]


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/admin/login", include_in_schema=False)
def admin_login(req: LoginRequest, request: Request):
    """Exchange username + password for a signed session token.

    Not gated by `require_admin` (it is how you obtain the credential). Only
    active when ADMIN_USERS is configured; rate-limited per (IP, username).
    """
    if not adminauth.load_users():
        raise HTTPException(status_code=404, detail="login disabled (no accounts configured)")
    ip = request.client.host if request.client else "?"
    key = f"{ip}:{req.username}"
    if adminauth.rate_limited(key):
        raise HTTPException(status_code=429, detail="too many attempts — wait a few minutes")
    if not adminauth.authenticate(req.username.strip(), req.password):
        adminauth.record_fail(key)
        raise HTTPException(status_code=401, detail="invalid username or password")
    adminauth.clear_fails(key)
    token, exp = adminauth.issue_session(req.username.strip())
    return {"token": token, "username": req.username.strip(), "expires_at": exp}


@app.get("/admin/me", include_in_schema=False, dependencies=_ADMIN)
def admin_me(request: Request):
    """Who am I — used by the console to confirm a session is still valid."""
    return {"username": adminauth.verify_session(_supplied_token(request)) or ""}

_STATIC = Path(__file__).parent / "static"
# The student-facing React SPA (built with `npm run build`). Its assets are
# absolute (/assets/...), so we mount that directory at the root and serve the
# SPA index at GET / (and /chat as a friendly alias).
_PORTAL = Path(__file__).resolve().parents[2] / "ritaj-student-portal" / "dist"

if (_PORTAL / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_PORTAL / "assets"), name="assets")

# Backend-owned static files (e.g. the team photos for the about-the-makers reply).
app.mount("/static", StaticFiles(directory=_STATIC), name="static")


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str

    @field_validator("content")
    @classmethod
    def _bound_content(cls, value: str) -> str:
        if len(value) > settings.max_message_chars:
            raise ValueError(
                f"history turn exceeds {settings.max_message_chars} characters"
            )
        return value


class ChatRequest(BaseModel):
    """The /chat and /v2/chat request body.

    Length bounds are validated here, not in the handler, so an oversized
    request is rejected before any of it is used to build a prompt — the prompt
    is what costs money on a metered provider.

    The bound is read from `settings.max_message_chars` at validation time
    rather than baked into `Field(max_length=...)` at import. There used to be
    three different answers to "how long may a message be?" — `MAX_MESSAGE_CHARS`
    said 2000 and was never read, the schema said 8000, and the extension had no
    limit at all. One setting, consulted everywhere, is the only version of this
    that stays true.
    """

    message: str = Field(min_length=1)
    # Conversation memory: the client sends its prior turns with every request
    # (the server stays stateless — nothing is cached per chat server-side).
    history: list[ChatTurn] = Field(default_factory=list, max_length=50)

    @field_validator("message")
    @classmethod
    def _bound_message(cls, value: str) -> str:
        if len(value) > settings.max_message_chars:
            raise ValueError(f"message exceeds {settings.max_message_chars} characters")
        return value
    # Optional client metadata, logged so the admin console can group a
    # conversation's turns and see which client a question came from.
    session_id: str | None = Field(default=None, max_length=100)
    client: str | None = Field(default=None, max_length=40)
    # v2 additions. Keep `locale` for older clients; reply language follows
    # the message even when a client sends its interface language.
    # `current_ritaj_path` is accepted for forward
    # compatibility and deliberately unused: the first release sends no browsing
    # context at all, which is what lets the store listing say so (Phase 8).
    locale: Literal["ar", "en"] | None = None
    current_ritaj_path: str | None = Field(default=None, max_length=200)
    # Deprecated: a self-reported display name. The portal no longer collects
    # one (Phase 8) and it is only ever stored in the opt-in "full" log mode.
    # Kept so an older published client's request still validates instead of
    # 422-ing. Not marked deprecated=True on the field itself: pydantic emits a
    # DeprecationWarning on every read, which would fire on every request.
    user: str | None = Field(default=None, max_length=100)


def _bounded_history(req: ChatRequest) -> list[dict]:
    """Clamp client-sent history to sane bounds (turn count + chars per turn)."""
    turns = [
        {"role": t.role, "content": t.content.strip()[: settings.history_max_chars]}
        for t in req.history
        if t.content and t.content.strip()
    ]
    return turns[-settings.history_max_turns:]


@app.exception_handler(errors.PublicError)
async def _public_error_handler(request: Request, exc: errors.PublicError):
    """Return the stable code; keep the provider's words in the protected log.

    Raw exception text used to reach the browser, which could leak the upstream
    endpoint (the Cloudflare account id sits in its path) or a provider error
    body echoing the prompt.
    """
    log.warning("%s %s -> %s", request.method, request.url.path, exc)
    locale = request.headers.get("accept-language", "en")[:2].lower()
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(exc.public(locale), status_code=exc.http_status, headers=headers)


@app.exception_handler(Exception)
async def _unexpected_error_handler(request: Request, exc: Exception):
    """Anything that is not a PublicError still leaves as a stable code.

    Without this, an unhandled exception reached the student as Starlette's
    plain-text `Internal Server Error`, with no code a client could map to
    wording and no request id to find the traceback by — what every
    retrieval-bound question returned live on 22 Nov 2026.
    """
    request_id = getattr(request.state, "request_id", "")
    log.exception("%s %s unhandled request_id=%s", request.method, request.url.path, request_id)
    locale = request.headers.get("accept-language", "en")[:2].lower()
    body = errors.INTERNAL().public(locale)
    if request_id:
        body["request_id"] = request_id
    return JSONResponse(body, status_code=500,
                        headers={"X-Request-ID": request_id} if request_id else None)


def _admit(request: Request, req: ChatRequest) -> str:
    """Everything that must hold before the REQUEST is accepted. Returns the id.

    Split from provider admission on purpose (QA remediation, Phase 2). This
    used to check the daily LLM budget too, which meant an exhausted quota
    refused things that spend no provider tokens at all: the creator answer, a
    safe scope refusal, a retrieval abstention, and the navigation action a
    student most needs when the assistant cannot answer. QA case r2-10 is what
    that looks like from the student's side — the round stopped dead, and the
    page finder was never offered.

    What is left here is what must hold for ANY request, cheapest first:
      readiness  → the service can answer at all
      rate limit → this caller has had its share (429 + Retry-After)

    Provider admission — budget, circuit breaker, concurrency — is taken later,
    next to the call that actually spends money. See `_require_provider()`.
    """
    _require_ready()
    # Resolved through the configured trusted-proxy chain, not taken raw from
    # X-Forwarded-For — see ratelimit.client_ip.
    ratelimit.check(ratelimit.client_ip(request), req.session_id)
    return getattr(request.state, "request_id", "")


def _require_provider() -> None:
    """Refuse before a path that will reach the metered provider.

    A cheap pre-flight, not the enforcement: `llm.chat()` and `llm.chat_stream()`
    reserve the budget atomically immediately before every provider attempt, and
    that is what actually holds under concurrency and under a request that makes
    two calls. This exists so the refusal arrives *before* the SSE stream opens
    and before any `sources` event is sent — a 429 discovered halfway through a
    response is how a client ends up rendering an error next to a half-drawn
    answer.
    """
    budget.check()


def _require_ready() -> None:
    """Refuse chat until initialization finished — with a code, not a dead port.

    A client that receives `503 {"code":"INITIALIZING"}` knows to retry shortly.
    That is the whole reason readiness is modelled explicitly: during a cold
    start the service is *temporarily* unable to answer, which is different from
    being broken, and different again from not listening at all.
    """
    if not settings.startup_init:
        return  # tests and CLI tools: this process is not serving a real corpus

    # The ready path is gated again on the artifact itself. Boot already refuses
    # to initialize on a corpus the policy will not serve, so reaching here
    # means the process became ready some *other* way — a warm restart that
    # skipped the restore, an in-process rebuild, an admin retrain, a CURRENT
    # pointer edited under a running service. "May this artifact answer
    # students?" is a property of the artifact, not of how far boot got, so it
    # is asked at answer time and fails closed.
    if readiness.is_ready():
        refusal = corpus.serving_problem()
        if refusal:
            raise errors.NO_CORPUS(detail=refusal)
        return

    state = readiness.state()
    if state in ("starting", "initializing"):
        raise errors.INITIALIZING(detail=f"state={state}", retry_after=10)
    # An absent corpus is not an outage and will not clear on its own, so it
    # gets its own code rather than being flattened into "try again shortly".
    # The category is already public on /ready; reusing it here just means the
    # chat surface stops contradicting the readiness surface.
    if readiness.failure_code() == "CORPUS_UNAVAILABLE":
        raise errors.NO_CORPUS(detail="no approved corpus published")
    raise errors.NOT_READY(detail=f"state={state}", retry_after=30)


# --- Student portal ---------------------------------------------------------
@app.get("/", include_in_schema=False)
@app.get("/chat", include_in_schema=False)
def portal_page():
    """Serve the Ritaj student portal SPA (the student-facing UI)."""
    return FileResponse(_PORTAL / "index.html")


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return FileResponse(_PORTAL / "favicon.svg")


@app.get("/privacy", include_in_schema=False)
def privacy_page():
    """Privacy policy for the chatbot clients (the Chrome Web Store requires a
    public URL for it; the extension listing points here)."""
    return FileResponse(_STATIC / "privacy.html")


@app.get("/live")
def live():
    """Liveness: the process is up and serving. Never touches models or the store.

    This is the probe a host should restart on. It must not consult the vector
    store, load a model, or make a network call — a slow dependency would
    otherwise be indistinguishable from a dead process, and the platform would
    kill a container that was merely still warming up.
    """
    return {"status": "live", "state": readiness.state()}


@app.get("/ready")
def ready(request: Request):
    """Readiness: can this instance actually answer a question right now?

    503 while initializing or failed, so a load balancer withholds traffic
    without the process being restarted. The body names the state and the
    startup timings, which is what makes a slow boot diagnosable after the fact.

    Everything here is a *public* surface — an unauthenticated probe on the open
    internet. `readiness.snapshot()` is therefore sanitized: it carries a stable
    failure code and category, never the exception text, which can contain
    filesystem paths, provider URLs with the account id, or a secret name.
    """
    snap = readiness.snapshot()
    body = {
        "status": "ready" if readiness.is_ready() else "not-ready",
        **snap,
        "corpus": corpus.summary(),
        "llm": {"model": settings.llm_model, "circuit": llm.circuit_state()},
        # Whether the address used for rate limiting is plausibly the real
        # client. Silent and expensive in both directions — see ratelimit.py.
        "client_addressing": ratelimit.client_ip_diagnostics(request),
    }
    if readiness.is_ready():
        return body
    return JSONResponse(body, status_code=503)


@app.get("/health")
def health():
    """Backwards-compatible alias.

    The published extension and the portal both probe /health; it stays until
    those clients have rolled over. It reports *readiness*, which is what the
    old single route effectively promised.
    """
    if readiness.is_ready():
        return {"status": "ok", "state": "ready"}
    return JSONResponse({"status": "unavailable", "state": readiness.state()},
                        status_code=503)


@app.get("/capabilities")
def capabilities():
    """What this deployment can actually do, derived from the registries.

    The student portal's home view renders this. It exists because the portal
    previously described capabilities it did not have — a dashboard of invented
    courses, grades and a balance, over a backend whose scope guardrail declines
    every personal-record question by design (`guardrails._RESPONSE_PERSONAL`).
    A hard-coded list would drift back the same way, so nothing here is written
    twice: topics come from `data/sources.yaml`, destinations from
    `data/navigation.yaml`, and counts from the built corpus manifest.

    Public and unauthenticated, so it carries the same discipline as /ready:

      * only `approved: true` records are named. A review-queue entry is a
        question ("is this the right page?"), not a capability, and listing one
        would tell a student the assistant knows something it does not;
      * only `enabled: true` navigation actions are named, so flipping the kill
        switch withdraws a destination from the UI in the same redeploy that
        withdraws it from the answer path;
      * no filesystem path, no snapshot content, no owner email, no counts that
        reveal anything but size.
    """
    report = source_policy.load_and_validate(check_content=False)
    approved = [s for s in report.sources if s.approved]
    actions = [a for a in navigation.load_registry().values() if a.enabled]
    return {
        "corpus": corpus.summary(),
        "ready": readiness.is_ready(),
        "topics": [
            {
                "id": s.id,
                "title": s.title,
                "language": s.language,
                "url": s.canonical_url,
                "refresh": s.refresh,
                "stale": s.is_stale(),
            }
            for s in approved
        ],
        # Size of the review queue, without naming its members.
        "pending_topics": len(report.sources) - len(approved),
        "navigation": [
            {
                "id": a.id,
                "label_ar": a.label_ar,
                "label_en": a.label_en,
                "url": a.destination,
                "auth_required": a.auth_required,
            }
            for a in actions
        ],
        "pending_navigation": navigation.declared_count() - len(actions),
        # Per-feature readiness. A single `ready` boolean forced every client to
        # treat the whole product as one thing, so an absent corpus took the
        # page-finder down with it even though finding a page needs neither a
        # corpus nor a model. Clients degrade feature by feature off this block.
        "modes": _capability_modes(),
        # Stated positively so the portal renders the limits from the same
        # source of truth the guardrail enforces, rather than from UI copy.
        "limits": {
            "personal_records": False,   # grades, GPA, schedule, balance
            "sign_in_on_your_behalf": False,
            "public_ritaj_pages": True,
            "navigation_needs_confirmation": True,
        },
    }


def _capability_modes() -> dict:
    """Readiness split into the capabilities a client can use independently.

    `ready` (full factual chat) is the AND of the parts, so it keeps its old
    meaning for older clients. The parts are what let a new client keep working
    when only some of the system is up:

      live             the process answers. No dependency is consulted.
      navigation_ready an approved destination exists. Registry only — no vector
                       store, no embedder, no provider, so this stays true
                       through a corpus rebuild, a model outage and an exhausted
                       quota. It is the capability that survives.
      retrieval_ready  initialization finished, so the store and embedder work.
      generation_ready the provider is configured and neither the circuit
                       breaker nor the daily budget is refusing calls.
    """
    navigation_ready = any(a.enabled for a in navigation.load_registry().values())
    # Retrieval is only "ready" if what it would retrieve is allowed to answer.
    # A store full of withdrawn chunks is technically queryable and must still
    # report not-ready, or the portal tells a student factual chat works while
    # every question comes back NO_CORPUS.
    retrieval_ready = readiness.is_ready() and not (
        settings.startup_init and corpus.serving_problem()
    )
    # A missing key is the honest "not configured" case: production refuses to
    # start without one, but development and a mis-set Space would both reach
    # here, and a client should be told generation is unavailable rather than
    # discovering it one 500 at a time.
    #
    # `circuit_state()` returns a dict — {"open": bool, "consecutive_failures":
    # int}. This line compared it to the string "open", which is never equal to
    # a dict, so an open circuit reported generation as READY: the portal said
    # the assistant was working while every question failed immediately with
    # LLM_UNAVAILABLE. Read the field.
    generation_ready = (
        bool(settings.llm_api_key)
        and not llm.circuit_state()["open"]
        and budget.available()
    )
    return {
        "live": True,
        "navigation_ready": navigation_ready,
        "retrieval_ready": retrieval_ready,
        "generation_ready": generation_ready,
        "ready": retrieval_ready and generation_ready,
    }


# --- Navigation (independent of corpus, model and quota) --------------------
#
# These two routes are the reason the extension stays useful during an outage.
# They deliberately do NOT call _require_ready(): a reviewed destination is a
# fact about data/navigation.yaml, which is loaded at import and needs no vector
# store, no embedder and no provider. Gating them on full readiness is what made
# the flagship page-finder die whenever the corpus or the model was unavailable
# — which is most of the time, by design, until an approved corpus exists.
#
# Rate limiting still applies (they are public and unauthenticated); the daily
# neuron budget does not, because nothing here reaches a metered provider.
class NavigationResolveRequest(BaseModel):
    """A question to match against the reviewed intent phrases."""

    message: str = Field(min_length=1)
    locale: Literal["ar", "en"] | None = None
    session_id: str | None = Field(default=None, max_length=100)

    @field_validator("message")
    @classmethod
    def _bound_message(cls, value: str) -> str:
        if len(value) > settings.max_message_chars:
            raise ValueError(f"message exceeds {settings.max_message_chars} characters")
        return value


@app.get("/v2/navigation/actions")
def navigation_actions(request: Request):
    """Every enabled destination, for a client to render and to cache offline.

    The extension bundles its own copy of this list so the page-finder works
    with the backend entirely unreachable. This route is the fresher answer when
    the network is available — flipping `enabled: false` here withdraws a bad
    destination in one redeploy, without waiting on a Chrome Web Store review.
    That is the incident rollback for a bad URL, so it must not be gated on
    anything that can itself be broken.
    """
    ratelimit.check(ratelimit.client_ip(request), None)
    actions = [a for a in navigation.load_registry().values() if a.enabled]
    return {
        # A client compares this to its bundled copy and prefers the newer.
        "version": navigation.registry_version(),
        "actions": [
            {
                "id": a.id,
                "label_ar": a.label_ar,
                "label_en": a.label_en,
                "url": a.destination,
                "auth_required": a.auth_required,
                "requires_confirmation": a.requires_confirmation,
                "intents_ar": a.intents_ar,
                "intents_en": a.intents_en,
                "path_ar": a.path_ar,
                "path_en": a.path_en,
                "min_confidence": a.min_confidence,
            }
            for a in actions
        ],
        "pending": navigation.declared_count() - len(actions),
    }


@app.post("/v2/navigation/resolve")
def navigation_resolve(req: NavigationResolveRequest, request: Request):
    """Match a question to one reviewed action, or to nothing.

    Nothing is the common and correct answer. The resolver is pure phrase
    containment over reviewed strings (navigation._intent_match), so the model
    is not involved and cannot be: the most this route can return is an id a
    human already approved, which is the ADR-002 rule stated as an endpoint.
    """
    ratelimit.check(ratelimit.client_ip(request), req.session_id)
    action = navigation.resolve(req.message, None, query_language(req.message))
    return {"action": action, "version": navigation.registry_version()}


# --- Admin dashboard --------------------------------------------------------
@app.get("/admin", include_in_schema=False)
def admin_page():
    """The operator console: 3D + process view and the calibration tab."""
    return FileResponse(_STATIC / "admin.html")


@app.get("/viz", include_in_schema=False)
def viz_redirect():
    """The dashboard moved to /admin; keep the old path working."""
    return RedirectResponse("/admin")


@app.get("/admin/points", dependencies=_ADMIN)
def admin_points(refresh: bool = False):
    """The stored chunks projected to 3D via PCA.

    Returns an empty projection rather than 500 when no collection exists. A
    fresh deployment has no corpus by design, and that is precisely when an
    operator opens this page — a stack trace there says "broken" when the true
    answer is "nothing has been indexed yet".
    """
    if not vectorstore.collection_ready():
        return {"points": [], "explained_variance": [0.0, 0.0, 0.0],
                "basis_id": "empty", "corpus": "none-indexed"}
    return viz.points(refresh=refresh)


@app.get("/admin/chunks", dependencies=_ADMIN)
def admin_chunks():
    """How each raw document is split into chunks (current strategy)."""
    return viz.chunking()


@app.get("/admin/eval/golden", dependencies=_ADMIN)
def admin_eval_golden(judge: bool = False):
    """Run the full-pipeline golden-set eval (slow: one LLM call per case)."""
    return evaluation.run_golden(judge=judge)


@app.get("/admin/eval/chunking", dependencies=_ADMIN)
def admin_eval_chunking():
    """Run the chunk-size sweep + window-vs-structure comparison (slow)."""
    return evaluation.run_chunking_eval()


@app.get("/admin/eval/redteam", dependencies=_ADMIN)
def admin_eval_redteam():
    """Run the adversarial red-team suite through the live pipeline (slow)."""
    return evaluation.run_redteam()


@app.get("/admin/eval/threshold", dependencies=_ADMIN)
def admin_eval_threshold():
    """Sweep the grounding support-threshold over the golden set (slow)."""
    return evaluation.tune_threshold()


@app.post("/admin/query", dependencies=_ADMIN)
def admin_query(req: ChatRequest, basis_id: str = ""):
    """Embed a query and place it in the same 3D space as the chunks."""
    try:
        return viz.project_query(req.message, expected_basis=basis_id[:64])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/trace", dependencies=_ADMIN)
def admin_trace(req: ChatRequest):
    """Every retrieval-funnel stage (dense, BM25, fusion, rerank) for a query."""
    return trace(req.message)


@app.get("/admin/log", dependencies=_ADMIN)
def admin_log(limit: int = 200):
    """Recent interactions.

    In the default aggregate mode these carry verdicts, timings and source ids
    but no question or answer text — see chatlog.py. `summary` is the view an
    operator usually wants, and the one that stays meaningful in either mode.
    """
    return {"entries": chatlog.recent(limit), "summary": chatlog.summary()}


@app.get("/admin/egress", dependencies=_ADMIN)
def admin_egress():
    """Which layer of the outbound network path works, from inside this container.

    Answers the question the deployed evidence could not: chat dies with a TLS
    handshake timeout to the provider while retrieval succeeds against Qdrant —
    but those two connections differ in host *and* port, so neither variable was
    isolated. This probes DNS/TCP/TLS separately against a fixed set of hosts on
    both ports, and runs each HTTPS target through httpx with the environment
    trusted and ignored, because `llm.py` calls `httpx.post()` with the default
    `trust_env=True` and would silently obey an injected proxy.

    Targets come from configuration and a fixed list — never from the request.
    No credential is sent anywhere, so this costs no provider quota. See
    `egress.py` for what each target rules out.
    """
    return egress.run()


@app.get("/admin/usage", dependencies=_ADMIN)
def admin_usage():
    """Provider budget, concurrency and rate-limit posture."""
    return {
        "budget": budget.snapshot(),
        "concurrency": ratelimit.snapshot(),
        "llm": {"model": settings.llm_model, "circuit": llm.circuit_state()},
        "corpus": corpus.summary(),
    }


@app.post("/admin/log/purge", dependencies=_ADMIN)
def admin_log_purge():
    """Apply the retention period now, deleting entries past it."""
    return {"status": "ok", "removed": chatlog.purge_expired()}


@app.post("/admin/log/clear", dependencies=_ADMIN)
def admin_log_clear():
    """Wipe the chat interaction log."""
    chatlog.clear()
    return {"status": "ok", "entries": []}


# --- Admin: calibration + training ------------------------------------------
def _chunk_count() -> int | None:
    """Indexed-chunk count, or None if the vector store is unreachable."""
    try:
        from . import vectorstore
        return vectorstore.count()
    except Exception:
        return None


def _config_payload() -> dict:
    return {
        "spec": runtime_config.SPEC,
        "values": runtime_config.all_values(),
        "defaults": runtime_config.DEFAULTS,
        # Deployment settings (restart-only) shown read-only for context.
        "deployment": {
            "embed_model": settings.embed_model,
            "rerank_model": settings.rerank_model,
            "qdrant_url": settings.qdrant_url,
            "collection": settings.collection,
            "llm_base_url": settings.llm_base_url,
            "env_llm_model": settings.llm_model,
        },
        "chunks_indexed": _chunk_count(),
    }


@app.get("/admin/config", dependencies=_ADMIN)
def admin_get_config():
    """Calibration spec + live values (and read-only deployment settings)."""
    return _config_payload()


@app.post("/admin/config", dependencies=_ADMIN)
def admin_set_config(values: dict = Body(...)):
    """Update + persist calibration values; returns the full payload."""
    runtime_config.update(values)
    return _config_payload()


@app.post("/admin/config/reset", dependencies=_ADMIN)
def admin_reset_config():
    """Restore all calibration values to their defaults."""
    runtime_config.reset()
    return _config_payload()


@app.post("/admin/train", dependencies=_ADMIN)
def admin_train():
    """Rebuild the local embedded index with the current chunk settings.

    A remote deployment reads through a versioned alias. Rebuilding the plain
    collection here would either update a collection nobody reads or bypass the
    verified publish-and-swap workflow. Remote publication therefore stays an
    offline operator action (`scripts/build_index.py --publish`).
    """
    if config.qdrant_mode() != "embedded" or settings.qdrant_alias:
        raise HTTPException(
            status_code=409,
            detail=(
                "The dashboard rebuild is local-only. Build and validate a "
                "versioned corpus with scripts/build_index.py --publish, then "
                "move the remote Qdrant alias."
            ),
        )
    count = ingest.build_index()
    return {"status": "ok", "chunks_indexed": count,
            "strategy": runtime_config.get("chunk_strategy"),
            "chunk_target": runtime_config.get("chunk_target"),
            "chunk_overlap": runtime_config.get("chunk_overlap")}


def _sources(passages) -> list[dict]:
    """What the client shows under an answer: page, capture date, freshness.

    The canonical URL and `as_of` come from the source manifest, so a citation
    the student can click is the same page the model was shown — see
    generate._source_header, which builds the model-visible header from the same
    metadata.
    """
    out = []
    for _, meta in passages:
        entry = {
            "title": meta.get("title"),
            "source": meta.get("source"),
            "url": meta.get("url") or None,
            "as_of": (meta.get("as_of") or "")[:10] or None,
            "language": meta.get("language") or None,
        }
        if meta.get("stale") or source_policy.meta_is_stale(meta):
            entry["stale"] = True
        if meta.get("effective_to"):
            entry["effective_to"] = meta["effective_to"][:10]
        out.append(entry)
    return out


def _navigation_for(req: ChatRequest, passages=None) -> dict | None:
    """Resolve a reviewed navigation action, revalidating before it goes out.

    The resolver already returns registry entries only, so the second
    `validate_destination` call is redundant by construction — which is the
    point. It is the cheap invariant that catches a future edit making the
    resolver's output less trustworthy, on the one code path where being wrong
    changes the student's browser rather than just their information.
    """
    locale = query_language(req.message)
    try:
        action = navigation.resolve(req.message, passages, locale)
    except Exception:  # noqa: BLE001 — navigation must never break answering
        log.exception("navigation resolution failed")
        return None
    if not action:
        return None
    if navigation.validate_destination(action["url"]) is None:
        log.error("resolver produced an invalid destination for action %s", action.get("id"))
        return None
    return action


def _known_route(req: ChatRequest) -> tuple[str, dict] | None:
    """Answer a reviewed menu route without retrieval or model startup.

    Exact reviewed aliases take this path. Ambiguous questions continue into
    RAG, where source evidence is still required. The URL is always returned
    separately from the prose so a model cannot invent a destination.
    """
    locale = query_language(req.message)
    action = _navigation_for(req)
    if action and action.get("matched") == "intent":
        entry = navigation.get(action["id"])
        if entry:
            return entry.directions(locale), action
    return _followup_route(req)


def _followup_route(req: ChatRequest) -> tuple[str, dict] | None:
    """"Open it" / "افتحها" / "بالعربي" after a page answer: reuse that page.

    Only in navigation-only mode, only for a whole-message referential phrase
    (followup.py), and only to a page the previous answer named by its reviewed
    directions. After a generic fallback there is no page to reuse: the
    student gets the Site Map fallback again, never a guess.
    """
    if not settings.navigation_only or not req.history or not followup.is_referential(req.message):
        return None
    locale = followup.requested_locale(req.message) or query_language(req.message)
    entry = followup.previous_route(_bounded_history(req))
    if entry is None or navigation.validate_destination(entry.destination) is None:
        fallback = _site_map_action(req.message)
        if fallback is None:
            return None
        fallback = {**fallback, "matched": "followup_fallback"}
        return _navigation_fallback(req.message), fallback
    return entry.directions(locale), {**entry.payload(locale), "confidence": 1.0,
                                       "matched": "followup"}


def _record_known_route(req: ChatRequest, request: Request, answer: str, action: dict) -> None:
    """Log a reviewed-alias answer like every other answer.

    This path used to return without a chat-log row, so /admin/usage counted
    neither the most common kind of answer nor the phrasings that reached it —
    the evidence needed to tell which aliases students actually use.
    """
    verdict = {"followup": "followup_navigation",
               "followup_fallback": "followup_fallback"}.get(action.get("matched"),
                                                              "reviewed_navigation")
    chatlog.record(req.message, answer, verdict=verdict,
                   sources=[f"navigation:{action.get('id', '')}"],
                   user=req.user, session=req.session_id, client=req.client,
                   request_id=getattr(request.state, "request_id", ""))


def _calendar_route(req: ChatRequest) -> dict | None:
    """Observed current calendar fact plus the reviewed path to check it."""
    if not settings.navigation_only:
        return None
    locale = query_language(req.message)
    fact = calendar.answer(req.message, locale)
    entry = navigation.get("academic-calendar")
    if not fact or not entry or navigation.validate_destination(entry.destination) is None:
        return None
    if source_policy.check_url(fact["url"]) is not None:
        return None
    action = {**entry.payload(locale), "confidence": 1.0, "matched": "calendar"}
    title = "التقويم الأكاديمي 2026/2027" if locale == "ar" else "Academic Calendar 2026/2027"
    return {
        "answer": f"{fact['answer']} {entry.directions(locale)}",
        "repaired": False,
        "sources": [{"title": title, "source": "ritaj-calendar-2026-2027",
                     "url": fact["url"], "as_of": fact["captured_at"],
                     "language": locale, "verified": False}],
        "grounding": {"verdict": "observed_calendar", "event": fact["event"],
                      "term": fact["term"], "captured_at": fact["captured_at"],
                      "verified": False},
        "links": [{"label": title, "url": fact["url"]}],
        "navigation": action,
    }


_ROUTE_QUESTION = re.compile(
    r"\b(?:where|how\s+(?:do|can)\s+i\s+(?:find|open|reach|send|request)|"
    r"find|open|show\s+me|take\s+me\s+to)\b|"
    r"(?:وين|أين|اين|كيف|افتح|ورجيني|اعرض|دلني)", re.I
)


def _may_search_routes(req: ChatRequest) -> bool:
    """Navigation-only: may this question reach retrieval at all?

    With `nav_require_route_words` on, only questions carrying a route word
    ("where", "وين", "open"…) are searched. Off, every in-scope question is,
    and the route-note floor plus the topic check decide — see
    runtime_config for how that setting was chosen.
    """
    if not runtime_config.get("nav_require_route_words"):
        return True
    return bool(_ROUTE_QUESTION.search(req.message))


def _retrieved_route(req: ChatRequest, passages) -> tuple[str, dict] | None:
    """Use RAG evidence to select a reviewed click path for route questions."""
    if not passages or (not settings.navigation_only and not _ROUTE_QUESTION.search(req.message)):
        return None
    action = _navigation_for(req, passages)
    if not action or action.get("matched") != "source":
        return None
    entry = navigation.get(action["id"])
    if not entry or passages[0][1].get("source") not in entry.source_ids:
        return None
    locale = query_language(req.message)
    return entry.directions(locale), action


def _blocked_navigation_answer(req: ChatRequest, action: dict | None, scope: dict) -> str:
    """When a refusal has a reviewed page, give useful clicks without account claims."""
    if not action or scope.get("category") not in {"personal_data", "transaction"}:
        return scope["response"]
    entry = navigation.get(action["id"])
    if not entry:
        return scope["response"]
    locale = query_language(req.message)
    note = (
        "سجّل الدخول بنفسك؛ لا أستطيع الاطلاع على سجلك أو إرسال الطلب نيابةً عنك."
        if locale == "ar" else
        "Sign in yourself; I cannot access your record or submit the form for you."
    )
    return f"{entry.directions(locale)} {note}"


def _display_answer(req: ChatRequest, final: str, action: dict | None) -> str:
    """Show reviewed click directions for route questions, never model menu text."""
    if action and (settings.navigation_only or _ROUTE_QUESTION.search(req.message)):
        entry = navigation.get(action["id"])
        if entry:
            locale = query_language(req.message)
            return entry.directions(locale)
    if settings.navigation_only:
        return _navigation_fallback(req.message)
    return generate.student_directions(citations.strip(final), req.message)


def _navigation_fallback(question: str) -> str:
    return generate.localized(
        'In Ritaj, click "Site Map", then choose the page for your topic. '
        "I cannot verify a more exact path yet.",
        "في ريتاج: اضغط «Site Map»، ثم اختر الصفحة المناسبة لموضوعك. "
        "لا أستطيع التحقق من مسار أدق بعد.",
        question,
    )


def _site_map_action(question: str) -> dict | None:
    """Keep a reviewed button beside a generic navigation fallback."""
    entry = navigation.get("site-map")
    if not entry or navigation.validate_destination(entry.destination) is None:
        return None
    locale = generate.localized("en", "ar", question)
    return {**entry.payload(locale), "confidence": 1.0, "matched": "fallback"}


def _cited_passages(passages, answer_text: str):
    """Only cited evidence may supply a model-assisted navigation button."""
    indices = {
        int(number) - 1
        for group in re.findall(r"\[([\d\s,،]+)\]", answer_text)
        for number in re.findall(r"\d+", group)
    }
    return [passages[i] for i in sorted(indices) if 0 <= i < len(passages)]


def _abstain(question: str, log: dict, *, verdict: str = "abstained") -> dict:
    """No retrieved source cleared the relevance floor — say so, spend no tokens.

    Reaching the LLM with an empty source list invites it to answer from
    parametric memory, which is the one thing a grounded assistant must not do.

    `verdict` is what the chat log records. The response keeps the `abstained`
    grounding verdict published clients already render; a degraded answer is
    told apart in the log, where the operator looks, not in the client.
    """
    text = (_navigation_fallback(question) if settings.navigation_only else
            generate.localized(generate.NO_SOURCES, generate.NO_SOURCES_AR, question))
    chatlog.record(question, text, verdict=verdict, **log)
    body = {
        "answer": text,
        "repaired": False,
        "abstained": True,
        "sources": [],
        "grounding": {"verdict": "abstained"},
        "links": [],
    }
    action = _site_map_action(question) if settings.navigation_only else None
    if action:
        body["navigation"] = action
    return body


def _retrieval_failed(exc: Exception, question: str, log_fields: dict) -> dict:
    """The store could not be read. Degrade instead of a bare 500.

    Measured 22 Nov 2026: with the hosted vector store unreadable, every
    question that reached retrieval answered `500 Internal Server Error` while
    /live, /ready and /health all reported OK. Navigation must not depend on
    the corpus, so in navigation-only mode the student still gets the reviewed
    Site Map path. A full-RAG deployment has no honest fallback answer and
    reports NOT_READY ("try again shortly") with a stable code instead.

    The verdict `retrieval_unavailable` is what monitoring and /admin/log
    should alert on; the traceback stays in the protected log.
    """
    log.error("retrieval failed request_id=%s", log_fields.get("request_id", ""),
              exc_info=exc)
    if not settings.navigation_only:
        raise errors.NOT_READY(detail=f"retrieval failed: {type(exc).__name__}")
    return _abstain(question, log_fields, verdict="retrieval_unavailable")


@app.post("/v2/chat")
@app.post("/chat")
def chat(req: ChatRequest, request: Request):
    # Reviewed routes are available during model/corpus startup. Keep the same
    # network rate limit, and run the scope guard before offering a route.
    scope = guardrails.check_scope(req.message)
    calendar_body = _calendar_route(req) if scope["allowed"] else None
    if calendar_body:
        ratelimit.check(ratelimit.client_ip(request), req.session_id)
        chatlog.record(req.message, calendar_body["answer"], verdict="observed_calendar",
                       user=req.user, session=req.session_id, client=req.client,
                       request_id=getattr(request.state, "request_id", ""))
        return calendar_body
    route = _known_route(req) if scope["allowed"] else None
    if route:
        ratelimit.check(ratelimit.client_ip(request), req.session_id)
        answer_text, action = route
        _record_known_route(req, request, answer_text, action)
        return {
            "answer": answer_text, "repaired": False, "sources": [],
            "grounding": {"verdict": "reviewed_navigation"},
            "links": [], "navigation": action,
        }
    request_id = _admit(request, req)
    _log = dict(user=req.user, session=req.session_id, client=req.client,
                request_id=request_id)
    # Facts about the product itself — identity, audience, official status, who
    # made it. Deterministic, bilingual, no retrieval and no provider call, so
    # these keep answering with the quota spent and no corpus approved. See
    # product_info.py for why identity is a constant and not a generation.
    info = product_info.response(req.message)
    if info:
        chatlog.record(req.message, info["answer"], verdict=info["intent"], **_log)
        return {
            "answer": info["answer"], "repaired": False, "sources": [],
            "grounding": {"verdict": info["intent"]}, "links": [],
            "images": info["images"],
        }
    # Input guardrail: decline out-of-scope / personal-without-auth / harmful
    # before spending a retrieval + LLM call on them.
    if not scope["allowed"]:
        action = _navigation_for(req)
        blocked_answer = _blocked_navigation_answer(req, action, scope)
        chatlog.record(req.message, blocked_answer, blocked=scope["category"], **_log)
        body = {
            "answer": blocked_answer,
            "repaired": False,
            "blocked": scope["category"],
            "sources": [],
            "grounding": {"verdict": "blocked"},
            "links": [],
        }
        # A refused transaction still deserves the page the student can do it on
        # themselves — refusing and offering are not in tension.
        if action:
            body["navigation"] = action
        return body
    if settings.navigation_only and not _may_search_routes(req):
        return _abstain(req.message, _log)
    # Conversation memory: retrieval sees a standalone rewrite of follow-ups;
    # generation sees the actual prior turns.
    history = _bounded_history(req)
    # One stopwatch for the whole request, started before the first stage that
    # can be slow. The old one started AFTER condense and retrieve had run, so
    # `latency_ms` never included the embedding, the search or the rerank — the
    # stages that turned out to be worth measuring.
    profile = timing.Profile()
    with profile.span("condense"):
        query = req.message if settings.navigation_only else generate.condense(req.message, history)
    failure: Exception | None = None
    with profile.span("retrieve"):
        try:
            passages = retrieve(query, k=1 if settings.navigation_only else None,
                                profile=profile)
        except errors.PublicError:
            raise
        except Exception as exc:  # noqa: BLE001 — any store failure degrades the same way
            failure = exc
    # Handled outside the span: PublicError is frozen, and raising it through a
    # generator-based context manager fails when the manager sets __traceback__.
    if failure is not None:
        return _retrieval_failed(failure, req.message, _log)
    if not passages:
        return _abstain(req.message, _log)
    retrieved_route = _retrieved_route(req, passages)
    if retrieved_route:
        answer_text, action = retrieved_route
        chatlog.record(req.message, answer_text, verdict="source_navigation",
                       sources=[m.get("source") for _, m in passages],
                       latency_ms=profile.total_ms, stages=profile.snapshot(), **_log)
        return {
            "answer": answer_text, "repaired": False,
            "sources": _sources(passages),
            "grounding": {"verdict": "source_navigation"},
            "links": links.links_for(passages, "[1]"),
            "navigation": action,
        }
    if settings.navigation_only:
        return _abstain(req.message, _log)
    # Provider admission, taken HERE and not at request admission. Everything
    # above this line — the product-info answers, the scope refusal, the
    # navigation offer, and the no-sources abstention — costs no provider tokens
    # and must keep working with the day's quota spent. Everything below reaches
    # the provider.
    _require_provider()
    # Untrusted-source defense: flag AND redact instruction-override spans so the
    # model never sees them; generate + ground against the sanitized text.
    with profile.span("sanitize"):
        clean, injection = guardrails.sanitize(passages)
    with profile.span("generate"):
        with ratelimit.generation_slot():
            draft = answer(req.message, clean, history)
    # Ground-check the text the student actually sees, not the pre-repair draft.
    with profile.span("finalize"):
        final, report, repaired = generate.finalize(draft, clean, req.message)
    # Build the page links from the cited (raw) text first, then strip the [n]
    # markers from what the student actually sees.
    page_links = links.links_for(passages, final)
    nav = _navigation_for(req, _cited_passages(passages, final))
    shown = _display_answer(req, final, nav)
    if settings.navigation_only and not nav:
        nav = _site_map_action(req.message)
    chatlog.record(req.message, shown, verdict=report.get("verdict"),
                   repaired=repaired, injection=injection["detected"],
                   sources=[m.get("source") for _, m in passages],
                   latency_ms=profile.total_ms, stages=profile.snapshot(), **_log)
    return {
        "answer": shown,
        "repaired": repaired,
        "sources": _sources(passages),
        "grounding": report,
        # Citation coverage, stale sources, contradictory effective windows —
        # things every sentence can pass individually while the answer as a
        # whole still misleads.
        "checks": answer_checks.run(final, passages, report),
        "injection": injection,
        # The page link for the cited doc, taken from that chunk's own stored
        # canonical URL and re-validated against the source policy. Never
        # emitted by the model, and no longer a second map to keep in step.
        "links": page_links,
        # Reviewed navigation action, or absent. Never a model-produced URL.
        **({"navigation": nav} if nav else {}),
    }


@app.post("/v2/chat/stream")
@app.post("/chat/stream")
def chat_stream_route(req: ChatRequest, request: Request):
    """Stream the answer as Server-Sent Events.

    The scope guardrail runs first: a blocked request emits a single `blocked`
    event and stops. Otherwise retrieval runs (so citations are known up front),
    we send the sources as the opening event (plus an `injection` event if a
    retrieved chunk looks adversarial), then stream the answer token-by-token.
    Once the full answer is in hand we run the grounding guardrail and send its
    verdict, then a final done event carrying the request id.

    Event order is part of the contract: sources → [injection] → token* →
    grounding → [repair] → links → [navigation] → done. Clients must ignore
    event types they do not recognise, so a later release can add one without
    breaking a published extension.

    Admission (readiness, rate limit, budget) happens here, before the response
    starts. Once the stream is open the only way to report a refusal is an
    `error` event the client may already have rendered tokens ahead of.
    """
    scope = guardrails.check_scope(req.message)
    calendar_body = _calendar_route(req) if scope["allowed"] else None
    if calendar_body:
        ratelimit.check(ratelimit.client_ip(request), req.session_id)
        request_id = getattr(request.state, "request_id", "")
        def calendar_events():
            yield f"data: {json.dumps({'type': 'sources', 'sources': calendar_body['sources']})}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'text': calendar_body['answer']})}\n\n"
            yield f"data: {json.dumps({'type': 'grounding', 'grounding': calendar_body['grounding']})}\n\n"
            yield f"data: {json.dumps({'type': 'links', 'links': calendar_body['links']})}\n\n"
            yield f"data: {json.dumps({'type': 'navigation', 'action': calendar_body['navigation']})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'request_id': request_id})}\n\n"
        return StreamingResponse(calendar_events(), media_type="text/event-stream")
    route = _known_route(req) if scope["allowed"] else None
    if route:
        ratelimit.check(ratelimit.client_ip(request), req.session_id)
        answer_text, action = route
        request_id = getattr(request.state, "request_id", "")
        _record_known_route(req, request, answer_text, action)
        def route_events():
            yield f"data: {json.dumps({'type': 'token', 'text': answer_text})}\n\n"
            yield f"data: {json.dumps({'type': 'navigation', 'action': action})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'request_id': request_id})}\n\n"
        return StreamingResponse(route_events(), media_type="text/event-stream")
    request_id = _admit(request, req)
    _log = dict(user=req.user, session=req.session_id, client=req.client,
                request_id=request_id)
    done = json.dumps({"type": "done", "request_id": request_id})

    # Take a generation slot BEFORE the response starts.
    #
    # This route had no concurrency cap at all — it was applied only to /chat,
    # which almost nothing calls, while the extension uses this one. A load test
    # against a stub provider found it: eight simultaneous requests against a cap
    # of two were all served.
    #
    # Acquired here rather than inside the generator so that BUSY is a clean 503
    # the client can retry, instead of an error event arriving after the sources
    # have already been rendered. Released in the generator's `finally`, which
    # runs on normal completion and on client disconnect alike.
    slot = ratelimit.generation_slot()
    slot.acquire()

    def events():
        try:
            yield from _stream_events()
        finally:
            # Runs on normal completion, on an exception, and on client
            # disconnect (Starlette closes the generator, raising GeneratorExit).
            # A slot leaked here would permanently shrink capacity.
            slot.release()

    def _stream_events():
        # Product facts (identity / audience / official status / creator):
        # deterministic, bilingual, no provider call. Emitted as the `about`
        # event, which every published client already renders as a complete
        # answer, so this needs no client release to work.
        info = product_info.response(req.message)
        if info:
            chatlog.record(req.message, info["answer"], verdict=info["intent"], **_log)
            yield ("data: " + json.dumps({
                "type": "about", "answer": info["answer"],
                "images": info["images"], "intent": info["intent"],
            }) + "\n\n")
            yield f"data: {done}\n\n"
            return
        # Blocked input: send the decline as the answer and stop — no retrieval.
        if not scope["allowed"]:
            blocked_action = _navigation_for(req)
            blocked_answer = _blocked_navigation_answer(req, blocked_action, scope)
            chatlog.record(req.message, blocked_answer, blocked=scope["category"], **_log)
            yield f"data: {json.dumps({'type': 'blocked', 'category': scope['category'], 'answer': blocked_answer})}\n\n"
            # A refused transaction still gets the page to do it on.
            if blocked_action:
                yield f"data: {json.dumps({'type': 'navigation', 'action': blocked_action})}\n\n"
            yield f"data: {done}\n\n"
            return

        if settings.navigation_only and not _may_search_routes(req):
            result = _abstain(req.message, _log)
            yield f"data: {json.dumps({'type': 'blocked', 'category': 'no_reviewed_route', 'answer': result['answer']})}\n\n"
            if result.get("navigation"):
                yield f"data: {json.dumps({'type': 'navigation', 'action': result['navigation']})}\n\n"
            yield f"data: {done}\n\n"
            return

        # Conversation memory: retrieval sees a standalone rewrite of follow-ups;
        # generation sees the actual prior turns.
        history = _bounded_history(req)
        profile = timing.Profile()
        with profile.span("condense"):
            query = req.message if settings.navigation_only else generate.condense(req.message, history)
        failure: Exception | None = None
        with profile.span("retrieve"):
            try:
                passages = retrieve(query, k=1 if settings.navigation_only else None,
                                    profile=profile)
            except errors.PublicError:
                raise
            except Exception as exc:  # noqa: BLE001 — see _retrieval_failed
                failure = exc
        if failure is not None:
            try:
                result = _retrieval_failed(failure, req.message, _log)
            except errors.PublicError as public:
                # The response is already open: report it as an event.
                yield f"data: {json.dumps({'type': 'error', **public.public()})}\n\n"
                yield f"data: {done}\n\n"
                return
            yield f"data: {json.dumps({'type': 'blocked', 'category': 'no_reviewed_route', 'answer': result['answer']})}\n\n"
            if result.get("navigation"):
                yield f"data: {json.dumps({'type': 'navigation', 'action': result['navigation']})}\n\n"
            yield f"data: {done}\n\n"
            return
        if not passages:
            # Nothing cleared the abstention floor. Emit the decline as the
            # answer and stop — no LLM call, so an unanswerable question costs
            # no quota.
            result = _abstain(req.message, _log)
            yield f"data: {json.dumps({'type': 'blocked', 'category': 'no_sources', 'answer': result['answer']})}\n\n"
            if result.get("navigation"):
                yield f"data: {json.dumps({'type': 'navigation', 'action': result['navigation']})}\n\n"
            yield f"data: {done}\n\n"
            return
        retrieved_route = _retrieved_route(req, passages)
        if retrieved_route:
            answer_text, action = retrieved_route
            chatlog.record(req.message, answer_text, verdict="source_navigation",
                           sources=[m.get("source") for _, m in passages],
                           latency_ms=profile.total_ms, stages=profile.snapshot(), **_log)
            yield f"data: {json.dumps({'type': 'sources', 'sources': _sources(passages)})}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'text': answer_text})}\n\n"
            yield f"data: {json.dumps({'type': 'grounding', 'grounding': {'verdict': 'source_navigation'}})}\n\n"
            yield f"data: {json.dumps({'type': 'links', 'links': links.links_for(passages, '[1]')})}\n\n"
            yield f"data: {json.dumps({'type': 'navigation', 'action': action})}\n\n"
            yield f"data: {done}\n\n"
            return
        if settings.navigation_only:
            result = _abstain(req.message, _log)
            yield f"data: {json.dumps({'type': 'blocked', 'category': 'no_reviewed_route', 'answer': result['answer']})}\n\n"
            if result.get("navigation"):
                yield f"data: {json.dumps({'type': 'navigation', 'action': result['navigation']})}\n\n"
            yield f"data: {done}\n\n"
            return
        # Provider admission, before the first content event. A refusal
        # discovered after `sources` has been sent is how a client ends up
        # rendering an error beside a half-drawn answer — QA case r1-12, where
        # the quota message appeared next to the previous answer's content.
        try:
            _require_provider()
        except errors.PublicError as exc:
            log.warning("chat stream refused before opening: %s", exc)
            yield f"data: {json.dumps({'type': 'error', **exc.public()})}\n\n"
            yield f"data: {done}\n\n"
            return
        yield f"data: {json.dumps({'type': 'sources', 'sources': _sources(passages)})}\n\n"
        # Flag AND redact instruction-override spans before they reach the model.
        with profile.span("sanitize"):
            clean, injection = guardrails.sanitize(passages)
        if injection["detected"]:
            yield f"data: {json.dumps({'type': 'injection', 'injection': injection})}\n\n"
        try:
            # A streamed draft has not passed grounding, evidence or URL checks.
            # Hold it until those gates finish; otherwise an injected or invented
            # instruction reaches the student before a later repair event.
            draft = "".join(answer_stream(req.message, clean, history))
            profile.mark("last_token")
            # finalize() re-checks the repaired text, so the verdict sent to the
            # client describes what the client will display.
            with profile.span("finalize"):
                final, report, repaired = generate.finalize(draft, clean, req.message)
            with profile.span("checks"):
                checks = answer_checks.run(final, passages, report)
            action = _navigation_for(req, _cited_passages(passages, final))
            shown = _display_answer(req, final, action)
            if settings.navigation_only and not action:
                action = _site_map_action(req.message)
            readiness.mark("first_token")
            profile.mark("first_token")
            yield f"data: {json.dumps({'type': 'token', 'text': shown})}\n\n"
            yield f"data: {json.dumps({'type': 'grounding', 'grounding': report, 'checks': checks})}\n\n"
            # Page links last (after the answer settles) so they're keyed on the
            # citations actually present in the final text, mirroring grounding.
            yield f"data: {json.dumps({'type': 'links', 'links': links.links_for(passages, final)})}\n\n"
            # Navigation last of the content events: it is an offer to change
            # browser state, so it should follow the answer that justifies it.
            if action:
                yield f"data: {json.dumps({'type': 'navigation', 'action': action})}\n\n"
            # The streamed route recorded no latency at all — which is why 881
            # of 888 logged interactions had none, on the route the extension
            # uses. It records both now, and the stage breakdown with them.
            chatlog.record(req.message, shown, verdict=report.get("verdict"),
                           repaired=repaired, injection=injection["detected"],
                           sources=[m.get("source") for _, m in passages],
                           latency_ms=profile.total_ms, stages=profile.snapshot(),
                           **_log)
        except errors.PublicError as exc:
            # A clean error event rather than aborting the socket (which the
            # browser surfaces as an opaque "Failed to fetch"). The student gets
            # the stable code; the provider's actual message stays in the log.
            log.warning("chat stream failed: %s", exc)
            yield f"data: {json.dumps({'type': 'error', **exc.public()})}\n\n"
        except Exception as exc:  # noqa: BLE001 — last line before the socket
            log.exception("unexpected chat stream failure")
            internal = errors.INTERNAL(detail=f"{type(exc).__name__}: {exc}")
            yield f"data: {json.dumps({'type': 'error', **internal.public()})}\n\n"
        yield f"data: {done}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
