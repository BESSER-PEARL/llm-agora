"""Local provider connections and governed real-model runs."""
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import asyncio
from contextlib import asynccontextmanager, suppress
import logging
from pydantic import ValidationError

from confident_answers.engine_bridge import GovernancePolicyError, engine_status, open_imported_ballot
from confident_answers.models import (
    MAX_WEB_AGENTS, ConnectionRequest, ContinueDemoRunRequest, ContinueRunRequest, DemoRunRequest,
    GovernanceValidationRequest, RerunReviewsRequest, RunRequest,
)
from confident_answers.providers import PROVIDERS, ProviderError, list_models
from confident_answers.run import ContinuationError, continue_run, execute_run, rerun_reviews
from confident_answers.store import ContinuationCapacityError
from services.orchestrator.demo import DemoError, continue_demo_run, execute_demo_run
from services.orchestrator.security import Rejected, SecurityMiddleware, SecurityState, Settings

@asynccontextmanager
async def lifespan(app):
    async def expire_memory():
        while True:
            await asyncio.sleep(60)
            app.state.security.cleanup()
    cleanup = asyncio.create_task(expire_memory())
    try:
        yield
    finally:
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup


app = FastAPI(title="Confident answers", version="1.0", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.state.security = SecurityState(Settings.from_env())
app.add_middleware(SecurityMiddleware, state=app.state.security)
# HTTP client debug output can contain authorization headers. Host logging
# must also keep these disabled and must never capture request bodies.
for logger_name in ("httpx", "httpcore"):
    logging.getLogger(logger_name).setLevel(logging.CRITICAL)
if app.state.security.settings.hosted:
    # Uvicorn otherwise logs raw continuation tokens in request paths.
    logging.getLogger("uvicorn.access").disabled = True

def require_provider(provider):
    if provider in {"ollama", "litellm"} and not app.state.security.settings.allow_local_providers:
        raise HTTPException(status_code=403, detail="Host-local providers are disabled by the administrator.")


@app.exception_handler(ContinuationCapacityError)
async def continuation_capacity(request, error):
    return JSONResponse(status_code=503, content={"detail": str(error)}, headers={"Retry-After": "60"})


@app.get("/api/session")
def session(request: Request):
    state, settings = app.state.security, app.state.security.settings
    cookie = request.cookies.get(settings.cookie_name)
    saved = state.lookup(cookie)
    if cookie and saved is None:
        response = JSONResponse(status_code=401, content={"detail": "Your session expired or ended. Refresh the page and reconnect providers."})
        response.delete_cookie(settings.cookie_name, secure=settings.hosted, httponly=True, samesite="strict")
        return response
    if saved:
        return {"csrfToken": saved[1].csrf}
    try:
        cookie, csrf = state.create(request.client.host)
    except Rejected as error:
        return JSONResponse(status_code=error.status, content={"detail": error.detail}, headers={"Retry-After": str(error.retry)})
    response = JSONResponse({"csrfToken": csrf})
    # Session cookie: no persistent expiry, Domain or client-readable identity.
    response.set_cookie(settings.cookie_name, cookie, secure=settings.hosted, httponly=True, samesite="strict", path="/")
    return response


@app.delete("/api/session")
def end_session(request: Request):
    app.state.security.revoke(request.state.session_id)
    response = Response(status_code=204)
    response.delete_cookie(app.state.security.settings.cookie_name, secure=app.state.security.settings.hosted,
                           httponly=True, samesite="strict")
    return response

@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # Input echoes can contain credentials; return only field locations.
    return JSONResponse(status_code=422, content={"detail": "Invalid run configuration",
        "fields": [".".join(str(part) if isinstance(part, int) or str(part) in {
            "body", "config", "credentials", "provider", "key", "retry", "prompt", "criteria",
            "solutions", "reviewers", "id", "model", "strategy", "ratio", "leaderId", "scenarioId",
            "governancePolicy", "solutionCount", "reviewerCount",
            "openai", "anthropic", "commandcode", "ollama", "litellm", "schemaVersion"} else "field"
            for part in issue["loc"]) for issue in error.errors()]})

@app.get("/api/health")
def health():
    return {"status": "ok", "engine": engine_status(),
        "providers": [{"id": key, "name": value["name"], "keyRequired": value["keyRequired"]}
                      for key, value in PROVIDERS.items()
                      if app.state.security.settings.allow_local_providers or key not in {"ollama", "litellm"}]}

@app.post("/api/models")
async def models(connection: ConnectionRequest):
    require_provider(connection.provider)
    try:
        result = await list_models(connection.provider, connection.key.get_secret_value())
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    return {"models": result}

@app.post("/api/runs")
async def run(request: RunRequest, http_request: Request):
    for agent in request.config.solutions + request.config.reviewers:
        require_provider(agent.provider)
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await execute_run(request, store=http_request.state.continuation_store)
    except (ProviderError, GovernancePolicyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None


@app.post("/api/governance/validate")
def validate_governance(request: GovernanceValidationRequest):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    solution_slots = [f"solution_{number}" for number in range(1, MAX_WEB_AGENTS + 1)]
    reviewer_slots = {f"reviewer_{number}": number for number in range(1, MAX_WEB_AGENTS + 1)}
    solution_ids = set(solution_slots[:request.solutionCount]) if request.solutionCount is not None else None
    reviewer_ids = set(list(reviewer_slots)[:request.reviewerCount]) if request.reviewerCount is not None else None
    try:
        ballot = open_imported_ballot(request.governancePolicy, solution_ids, reviewer_ids, "validation")
        solution_count = len(ballot.element_ids)
        if not 2 <= solution_count <= len(solution_slots) or set(ballot.element_ids) != set(solution_slots[:solution_count]):
            raise GovernancePolicyError("The policy must list two to nine consecutive solution IDs starting with solution_1.")
        if not set(ballot.reviewer_ids) <= reviewer_slots.keys():
            raise GovernancePolicyError("Use reviewer IDs from reviewer_1 through reviewer_9.")
    except GovernancePolicyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    return {"policyId": ballot.policy_id, "reviewerIds": ballot.reviewer_ids,
            "minimumParticipants": ballot.minimum_participants, "solutionCount": solution_count,
            "minimumReviewerCount": max(reviewer_slots[name] for name in ballot.reviewer_ids)}

@app.post("/api/demo/runs")
async def demo_run(request: DemoRunRequest, http_request: Request):
    engine = engine_status()
    if not engine["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        result = await execute_demo_run(request, engine_version=engine["version"], store=http_request.state.continuation_store)
    except DemoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this demo run") from None
    return result

@app.post("/api/runs/{token}/continue")
async def resume_run(token: str, request: ContinueRunRequest, http_request: Request):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await continue_run(token, request, store=http_request.state.continuation_store)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None

@app.post("/api/demo/runs/{token}/continue")
async def resume_demo_run(token: str, request: ContinueDemoRunRequest, http_request: Request):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await continue_demo_run(token, request, store=http_request.state.continuation_store)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except DemoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this demo run") from None


@app.post("/api/runs/{token}/reviews")
async def restart_reviews(token: str, request: RerunReviewsRequest, http_request: Request):
    for reviewer in request.reviewers:
        require_provider(reviewer.provider)
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await rerun_reviews(token, request, store=http_request.state.continuation_store)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except (ProviderError, GovernancePolicyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except ValidationError:
        raise HTTPException(status_code=422, detail="Invalid reviewer configuration; keep the designated leader when using leader-driven governance") from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None


@app.api_route("/api/{unmatched:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def missing_api(unmatched: str):
    raise HTTPException(status_code=404, detail="API endpoint not found")


# Serve only the built public assets, never the repository/verification files.
dist = Path(__file__).resolve().parents[2] / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="production")
elif app.state.security.settings.hosted:
    raise RuntimeError("Build the production website before starting hosted mode")
