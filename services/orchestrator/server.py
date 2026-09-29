"""Local API connecting form selections to the existing Decision Engine."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from services.orchestrator.engine_bridge import evaluate_fixture
from services.orchestrator.policy_compiler import compile_config
from services.orchestrator.synthetic import scripted_outputs


app = FastAPI(title="governance-llm-web API", version="0.1.0")


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schemaVersion: str
    config: dict[str, Any]
    scenarioId: str


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "synthetic-engine-demo"}


@app.post("/api/simulations")
def run_simulation(request: SimulationRequest) -> dict[str, Any]:
    if request.schemaVersion != "0.1.0":
        raise HTTPException(status_code=422, detail="Unsupported request version")
    try:
        dsl, workflow = compile_config(request.config)
        outputs = scripted_outputs(request.config, request.scenarioId)
        audit = evaluate_fixture({
            "schemaVersion": "0.1.0",
            "scenarioId": request.scenarioId,
            "config": request.config,
            "workflow": workflow,
            "dsl": dsl,
            "outputs": outputs,
        })
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "schemaVersion": "0.1.0",
        "mode": "synthetic-engine-demo",
        "dsl": dsl,
        "workflow": workflow,
        "outputs": outputs,
        "engineAudit": audit,
    }
