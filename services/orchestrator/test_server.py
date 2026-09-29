import json

import pytest
from fastapi.testclient import TestClient

from services.orchestrator.engine_bridge import PROJECT_ROOT
from services.orchestrator.policy_compiler import compile_config
from services.orchestrator.server import app
from services.orchestrator.synthetic import scripted_outputs


CASES = sorted((PROJECT_ROOT / "fixtures" / "engine-cases").glob("*.json"))
client = TestClient(app)


@pytest.mark.parametrize("path", CASES, ids=lambda path: path.stem)
def test_api_compiles_and_evaluates_customizable_synthetic_runs(path) -> None:
    fixture = json.loads(path.read_text(encoding="utf-8"))
    dsl, workflow = compile_config(fixture["config"])
    assert dsl == fixture["dsl"]
    assert workflow == fixture["workflow"]
    outputs = scripted_outputs(fixture["config"], fixture["scenarioId"])
    assert outputs == fixture["outputs"]

    response = client.post("/api/simulations", json={
        "schemaVersion": "0.1.0",
        "config": fixture["config"],
        "scenarioId": fixture["scenarioId"],
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["mode"] == "synthetic-engine-demo"
    assert result["dsl"] == fixture["dsl"]
    assert result["workflow"] == fixture["workflow"]
    assert result["outputs"] == fixture["outputs"]
    assert result["engineAudit"]["engineDecision"] == fixture["expected"]["engineDecision"]
    assert [phase["decision"] for phase in result["engineAudit"]["phases"]] == [
        phase["decision"] for phase in fixture["expected"]["phases"]
    ]


def test_bad_config_is_not_evaluated() -> None:
    response = client.post("/api/simulations", json={
        "schemaVersion": "0.1.0",
        "config": {
            "schemaVersion": "0.1.0",
            "templateId": "panel",
            "layers": [{"id": "layer_1", "agentCount": 0, "procedure": "MajorityPolicy"}],
        },
        "scenarioId": "support",
    })
    assert response.status_code == 422


def test_unknown_scenario_is_not_evaluated() -> None:
    fixture = json.loads((PROJECT_ROOT / "fixtures" / "engine-cases" / "panel-support.json").read_text())
    response = client.post("/api/simulations", json={
        "schemaVersion": "0.1.0",
        "config": fixture["config"],
        "scenarioId": "unlisted",
    })
    assert response.status_code == 422


def test_changed_deadline_is_compiled_and_parsed() -> None:
    fixture = json.loads((PROJECT_ROOT / "fixtures" / "engine-cases" / "panel-support.json").read_text())
    fixture["config"]["layers"][0]["deadlineDays"] = 10
    response = client.post("/api/simulations", json={
        "schemaVersion": "0.1.0",
        "config": fixture["config"],
        "scenarioId": "support",
    })
    assert response.status_code == 200, response.text
    assert "Deadline: 10 days" in response.json()["dsl"]
    assert response.json()["engineAudit"]["engineDecision"] == "accepted"


@pytest.mark.parametrize("duration", [0, 1.5, 366, "10"])
def test_invalid_deadline_is_rejected(duration) -> None:
    fixture = json.loads((PROJECT_ROOT / "fixtures" / "engine-cases" / "panel-support.json").read_text())
    fixture["config"]["layers"][0]["deadlineDays"] = duration
    response = client.post("/api/simulations", json={
        "schemaVersion": "0.1.0",
        "config": fixture["config"],
        "scenarioId": "support",
    })
    assert response.status_code == 422


def test_health_reports_synthetic_mode() -> None:
    assert client.get("/api/health").json() == {"status": "ok", "mode": "synthetic-engine-demo"}
