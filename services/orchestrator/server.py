"""Local provider connections and governed real-model runs."""
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from services.orchestrator.demo import DemoError, execute_demo_run
from services.orchestrator.engine_bridge import engine_status
from services.orchestrator.models import ConnectionRequest, DemoRunRequest, RunRequest
from services.orchestrator.providers import PROVIDERS, ProviderError, list_models
from services.orchestrator.run import execute_run

app = FastAPI(title="Governed answers", version="1.0")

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
        result = await execute_demo_run(request)
    except DemoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except (ValueError, ImportError):
        raise HTTPException(status_code=503, detail="The decision engine could not evaluate this demo run") from None
    return {**result, "execution": {"mode": "demo", "scenarioId": request.scenarioId,
                                   "engineVersion": engine["version"]}}
