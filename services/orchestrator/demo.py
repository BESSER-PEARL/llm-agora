"""Server-owned artificial model responses, evaluated by the ordinary workflow."""
import json
from pathlib import Path

from services.orchestrator.models import ContinueDemoRunRequest, DemoRunRequest, RunConfig
from services.orchestrator.providers import ProviderError
from services.orchestrator.run import continue_workflow, execute_workflow, take_continuation

SCENARIOS = {item["id"]: item for item in json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures/demo/scenarios.json").read_text(encoding="utf-8"))}

class DemoError(ValueError):
    pass

def _response_source(scenario, *, recovery=False):
    async def complete(agent, prompt, instructions, reviewer):
        output = scenario["outputs"][agent.id]
        if "error" in output:
            raise ProviderError(output["error"])
        return output.get("retryText", output["text"]) if recovery else output["text"]
    return complete


async def execute_demo_run(request: DemoRunRequest, *, engine_version=None, store=None) -> dict:
    scenario = SCENARIOS.get(request.scenarioId)
    if scenario is None:
        raise DemoError("Unknown demo scenario")
    if request.config != RunConfig.model_validate(scenario["config"]):
        raise DemoError("This setup does not match the demo inputs. Reload the scenario preset before running.")
    if scenario.get("requestError"):
        raise DemoError(scenario["requestError"])

    return await execute_workflow(request.config, _response_source(scenario), mode="demo",
        execution={"mode": "demo", "scenarioId": request.scenarioId, "engineVersion": engine_version}, store=store)


async def continue_demo_run(token: str, request: ContinueDemoRunRequest, *, store=None) -> dict:
    state = take_continuation(token, "demo", store=store)
    if not request.retry:
        return await continue_workflow(state, retry=False, store=store)
    scenario = SCENARIOS.get(state.execution["scenarioId"])
    if scenario is None:
        raise DemoError("Unknown demo scenario")
    return await continue_workflow(state, _response_source(scenario, recovery=True), retry=True, store=store)
