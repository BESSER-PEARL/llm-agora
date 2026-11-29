"""Local provider connections and governed real-model runs."""
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from services.orchestrator.demo import DemoError, continue_demo_run, execute_demo_run
from confident_answers.engine_bridge import engine_status
from confident_answers.models import ConnectionRequest, ContinueDemoRunRequest, ContinueRunRequest, DemoRunRequest, RunRequest, RerunReviewsRequest
from confident_answers.providers import PROVIDERS, ProviderError, list_models
from confident_answers.run import ContinuationError, continue_run, execute_run, rerun_reviews
from pydantic import ValidationError

app = FastAPI(title="Confident answers", version="1.0")

@app.middleware("http")
async def prevent_api_caching(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        # Includes results, continuation tokens, and validation/provider errors.
        response.headers["Cache-Control"] = "no-store"
    return response

@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # Input echoes can contain credentials; return only field locations.
    return JSONResponse(status_code=422, content={"detail": "Invalid run configuration",
        "fields": [".".join(str(part) for part in issue["loc"]) for issue in error.errors()]})

@app.get("/api/health")
def health():
    return {"status": "ok", "engine": engine_status(),
        "providers": [{"id": key, "name": value["name"], "keyRequired": value["keyRequired"]}
                      for key, value in PROVIDERS.items()]}

@app.post("/api/models")
async def models(connection: ConnectionRequest):
    try:
        result = await list_models(connection.provider, connection.key.get_secret_value())
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    return {"models": result}

@app.post("/api/runs")
async def run(request: RunRequest):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await execute_run(request)
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None

@app.post("/api/demo/runs")
async def demo_run(request: DemoRunRequest):
    engine = engine_status()
    if not engine["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        result = await execute_demo_run(request, engine_version=engine["version"])
    except DemoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this demo run") from None
    return result

@app.post("/api/runs/{token}/continue")
async def resume_run(token: str, request: ContinueRunRequest):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await continue_run(token, request)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None

@app.post("/api/demo/runs/{token}/continue")
async def resume_demo_run(token: str, request: ContinueDemoRunRequest):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await continue_demo_run(token, request)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except DemoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this demo run") from None


@app.post("/api/runs/{token}/reviews")
async def restart_reviews(token: str, request: RerunReviewsRequest):
    if not engine_status()["available"]:
        raise HTTPException(status_code=503, detail="The choice-voting engine is not installed")
    try:
        return await rerun_reviews(token, request)
    except ContinuationError as error:
        raise HTTPException(status_code=410, detail=str(error)) from None
    except ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except ValidationError:
        raise HTTPException(status_code=422, detail="Invalid reviewer configuration; keep the designated leader when using leader-driven governance") from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this run") from None
