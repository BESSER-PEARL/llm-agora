"""Server-owned artificial model responses, evaluated by the ordinary workflow."""
import json
from pathlib import Path

from services.orchestrator.models import DemoRunRequest, RunConfig
from services.orchestrator.providers import ProviderError
from services.orchestrator.run import execute_workflow

SCENARIOS = {item["id"]: item for item in json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures/demo/scenarios.json").read_text(encoding="utf-8"))}

class DemoError(ValueError):
    pass

async def execute_demo_run(request: DemoRunRequest) -> dict:
    scenario = SCENARIOS.get(request.scenarioId)
    if scenario is None:
        raise DemoError("Unknown demo scenario")
    if request.config != RunConfig.model_validate(scenario["config"]):
        raise DemoError("This setup does not match the demo inputs. Reload the scenario preset before running.")
    if scenario.get("requestError"):
        raise DemoError(scenario["requestError"])

    async def complete(agent, prompt, instructions, reviewer):
        output = scenario["outputs"][agent.id]
        if "error" in output:
            raise ProviderError(output["error"])
        return output["text"]

    return await execute_workflow(request.config, complete)
