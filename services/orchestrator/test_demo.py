"""Real-engine demo regressions, independent of every live provider adapter."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from governance.engine.choice_voting import ChoiceBallot

from services.orchestrator import providers, run, server
from services.orchestrator.demo import SCENARIOS

EXPECTED = json.loads((Path(__file__).resolve().parents[2] / "fixtures/demo/expected-results.json").read_text(encoding="utf-8"))
client = TestClient(server.app)

def payload(scenario_id="plurality"):
    return {"scenarioId": scenario_id, "config": deepcopy(SCENARIOS[scenario_id]["config"])}


def decline_if_requested(result, *, demo=True):
    if "continuation" not in result:
        return result
    prefix = "/api/demo/runs" if demo else "/api/runs"
    response = client.post(f"{prefix}/{result['continuation']['token']}/continue", json={"retry": False})
    assert response.status_code == 200, response.text
    return response.json()

@pytest.fixture(autouse=True)
def no_provider_access(monkeypatch):
    run._continuations.clear()
    complete = AsyncMock(side_effect=AssertionError("Demo called a live completion adapter"))
    network = AsyncMock(side_effect=AssertionError("Demo attempted an HTTP request"))
    monkeypatch.setattr(providers, "complete", complete)
    monkeypatch.setattr(providers, "list_models", AsyncMock(side_effect=AssertionError("Demo discovered live models")))
    monkeypatch.setattr(httpx.AsyncClient, "send", network)
    yield
    network.assert_not_called()
    run._continuations.clear()

@pytest.mark.parametrize("scenario_id", EXPECTED)
def test_demo_reproduces_the_authored_outcome_with_the_real_engine(monkeypatch, scenario_id):
    evaluations = []
    evaluate = ChoiceBallot.evaluate
    def track(ballot, **kwargs):
        result = evaluate(ballot, **kwargs)
        evaluations.append(result)
        return result
    monkeypatch.setattr(ChoiceBallot, "evaluate", track)
    response = client.post("/api/demo/runs", json=payload(scenario_id))
    assert response.status_code == 200, response.text
    actual, expected = response.json(), EXPECTED[scenario_id]
    if "continuation" in actual:
        assert actual["status"] == "awaiting_review_confirmation"
        assert actual["decision"] is None and evaluations == []
        actual = decline_if_requested(actual)
    assert actual["status"] == expected["status"]
    assert actual["reason"] == expected["reason"]
    assert (actual["winner"]["id"] if actual["winner"] else None) == expected["winnerId"]
    assert {item["id"]: item["status"] for item in actual["solutions"]} == expected["solutionStatuses"]
    assert {item["id"]: item["status"] for item in actual["reviews"]} == expected["reviewStatuses"]
    if expected["decision"] is None:
        assert actual["decision"] is None
        assert evaluations == []
    else:
        assert len(evaluations) == (2 if actual["status"] == "incomplete" else 1)
        assert {key: actual["decision"][key] for key in expected["decision"]} == expected["decision"]
        assert actual["decision"] == evaluations[0].to_dict()
        assert actual["decision"]["ballot_id"] == actual["id"]
        if actual["status"] == "incomplete":
            assert actual["partialDecision"]["status"] == evaluations[1].status
            assert evaluations[1].ballot_id == actual["id"] + "-partial"
    if actual["winner"]:
        assert actual["winner"]["text"] == SCENARIOS[scenario_id]["outputs"][expected["winnerId"]]["text"]
    assert actual["execution"] == {"mode": "demo", "scenarioId": scenario_id,
                                   "engineVersion": server.engine_status()["version"]}
    providers.complete.assert_not_called()

def test_demo_uses_the_engine_response_instead_of_a_stored_expected_result(monkeypatch):
    evaluate = ChoiceBallot.evaluate
    def changed(ballot, **kwargs):
        return replace(evaluate(ballot, **kwargs), status="no_decision", reason="engine_test_marker", winner_element_id=None)
    monkeypatch.setattr(ChoiceBallot, "evaluate", changed)
    actual = client.post("/api/demo/runs", json=payload()).json()
    assert actual["winner"] is None
    assert actual["status"] == "no_decision"
    assert actual["reason"] == "engine_test_marker"

def test_demo_creates_a_fresh_ballot_without_credentials_or_an_http_client(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Demo crossed the credential/HTTP boundary")
    monkeypatch.setattr(providers, "validate_credentials", forbidden)
    monkeypatch.setattr(httpx, "AsyncClient", forbidden)
    first = client.post("/api/demo/runs", json=payload()).json()
    second = client.post("/api/demo/runs", json=payload()).json()
    assert first["id"] != second["id"]
    assert first["winner"] == second["winner"]
    assert first["decision"]["counts"] == second["decision"]["counts"]

@pytest.mark.parametrize("failure", ["unavailable", "evaluation"])
def test_engine_failure_has_no_predefined_result_fallback(monkeypatch, failure):
    if failure == "unavailable":
        monkeypatch.setattr(server, "engine_status", lambda: {"available": False, "version": None})
    else:
        def fail(*args, **kwargs):
            raise ValueError("Synthetic engine failure")
        monkeypatch.setattr(ChoiceBallot, "evaluate", fail)
    response = client.post("/api/demo/runs", json=payload())
    assert response.status_code == 503
    assert "engine" in response.json()["detail"]
    assert "winner" not in response.json()

@pytest.mark.parametrize("field,value", [("prompt", "Another question"), ("criteria", "Another rubric"),
    ("solutions", []), ("reviewers", []), ("strategy", "majority")])
def test_demo_rejects_changed_setups_on_the_server(field, value):
    body = payload()
    body["config"][field] = value
    response = client.post("/api/demo/runs", json=body)
    assert response.status_code in (400, 422)

@pytest.mark.parametrize("change", ["model", "provider", "count", "ratio", "leader"])
def test_valid_but_nonmatching_demo_configs_are_rejected(change):
    body = payload("majority" if change == "ratio" else "leader" if change == "leader" else "plurality")
    if change == "model":
        body["config"]["solutions"][0]["model"] = "some-real-model"
    elif change == "provider":
        body["config"]["reviewers"][0]["provider"] = "anthropic"
    elif change == "count":
        body["config"]["solutions"].pop()
    elif change == "ratio":
        body["config"]["ratio"] = 0.6
    else:
        body["config"]["leaderId"] = "reviewer_1"
    response = client.post("/api/demo/runs", json=body)
    assert response.status_code == 400
    assert "Reload the scenario preset" in response.json()["detail"]

@pytest.mark.parametrize("field", ["credentials", "outputs", "decision", "winner"])
def test_demo_request_cannot_supply_credentials_responses_or_a_winner(field):
    body = payload()
    body[field] = {"secret": "do-not-echo"}
    response = client.post("/api/demo/runs", json=body)
    assert response.status_code == 422
    assert "do-not-echo" not in response.text

def test_unknown_scenario_is_rejected():
    body = payload()
    body["scenarioId"] = "unknown"
    response = client.post("/api/demo/runs", json=body)
    assert response.status_code == 400
    assert response.json()["detail"] == "Unknown demo scenario"

@pytest.mark.parametrize("scenario_id", ["connection-error", "request-error"])
def test_communication_error_presets_are_explicit_simulations(scenario_id):
    response = client.post("/api/demo/runs", json=payload(scenario_id))
    assert response.status_code == 400
    assert "Simulated" in response.json()["detail"]

@pytest.mark.parametrize("scenario_id", ["plurality", "leader", "missing"])
def test_demo_and_live_share_the_same_validation_and_governance(monkeypatch, scenario_id):
    outputs = SCENARIOS[scenario_id]["outputs"]
    async def synthetic(client, provider, model, key, prompt, instructions, *, reviewer=False):
        agent_id = model.removeprefix("demo-").replace("-", "_")
        output = outputs[agent_id]
        if "error" in output:
            raise providers.ProviderError(output["error"])
        return output["text"]
    monkeypatch.setattr(providers, "complete", synthetic)
    demo = decline_if_requested(client.post("/api/demo/runs", json=payload(scenario_id)).json())
    live = decline_if_requested(client.post("/api/runs", json={"config": payload(scenario_id)["config"],
        "credentials": {"openai": "synthetic-unused-key"}}).json(), demo=False)
    for key in ("status", "reason", "config", "solutions", "reviews", "winner"):
        assert demo[key] == live[key]
    for key in EXPECTED[scenario_id]["decision"]:
        assert demo["decision"][key] == live["decision"][key]


def test_demo_retries_only_invalid_artificial_reviews_after_confirmation(monkeypatch):
    scenario = deepcopy(SCENARIOS["missing"])
    scenario["outputs"]["reviewer_3"]["retryText"] = json.dumps({
        "candidateId": "solution_2", "rationale": "Artificial formatting recovery"})
    monkeypatch.setitem(SCENARIOS, "missing", scenario)
    def forbidden(*args, **kwargs):
        raise AssertionError("Demo continuation crossed the credential/HTTP boundary")
    monkeypatch.setattr(providers, "validate_credentials", forbidden)
    monkeypatch.setattr(httpx, "AsyncClient", forbidden)
    initial = client.post("/api/demo/runs", json=payload("missing")).json()
    assert initial["status"] == "awaiting_review_confirmation"
    assert initial["decision"] is None and initial["winner"] is None
    assert initial["continuation"]["reviewerIds"] == ["reviewer_3"]
    assert all(len(review["attempts"]) == 1 for review in initial["reviews"])
    token = initial["continuation"]["token"]
    response = client.post(f"/api/demo/runs/{token}/continue", json={"retry": True})
    assert response.status_code == 200, response.text
    final = response.json()
    assert final["solutions"] == initial["solutions"]
    assert final["config"] == initial["config"] and final["id"] == initial["id"]
    for index in (0, 1, 3, 4):
        assert final["reviews"][index] == initial["reviews"][index]
    assert [attempt["status"] for attempt in final["reviews"][2]["attempts"]] == ["invalid", "voted"]
    assert final["decision"]["counts"] == {"solution_1": 0, "solution_2": 3, "solution_3": 0}
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_4"]
    assert final["decision"]["abstained_reviewer_ids"] == ["reviewer_5"]
    assert "continuation" not in final
    assert client.post(f"/api/demo/runs/{token}/continue", json={"retry": True}).status_code in (404, 410)
    providers.complete.assert_not_called()


@pytest.mark.parametrize("retry", [False, True])
def test_demo_decline_or_exhausted_recovery_keeps_invalid_reviews_missing(monkeypatch, retry):
    scenario = deepcopy(SCENARIOS["missing"])
    scenario["outputs"]["reviewer_3"]["retryText"] = "Still invalid artificial response"
    monkeypatch.setitem(SCENARIOS, "missing", scenario)
    initial = client.post("/api/demo/runs", json=payload("missing")).json()
    response = client.post(f"/api/demo/runs/{initial['continuation']['token']}/continue", json={"retry": retry})
    assert response.status_code == 200, response.text
    final = response.json()
    assert final["status"] == "incomplete" and final["winner"] is None
    assert final["solutions"] == initial["solutions"]
    assert final["reviews"][2]["status"] == "invalid"
    assert len(final["reviews"][2]["attempts"]) == (2 if retry else 1)
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_3", "reviewer_4"]
    assert final["decision"]["abstained_reviewer_ids"] == ["reviewer_5"]
    assert "continuation" not in final
    providers.complete.assert_not_called()


def test_demo_continuation_rejects_credentials_and_cannot_use_a_live_token():
    initial = client.post("/api/demo/runs", json=payload("missing")).json()
    token = initial["continuation"]["token"]
    response = client.post(f"/api/demo/runs/{token}/continue", json={"retry": True, "credentials": {"openai": "private-key"}})
    assert response.status_code == 422 and "private-key" not in response.text
    assert client.post(f"/api/runs/{token}/continue", json={"retry": True}).status_code in (404, 410)
    assert decline_if_requested(initial)["status"] == "incomplete"


def test_authored_leader_demo_can_recover_without_rerunning_advisory_reviews():
    initial = client.post("/api/demo/runs", json=payload("leader-missing")).json()
    assert initial["continuation"]["reviewerIds"] == ["reviewer_2"]
    response = client.post(f"/api/demo/runs/{initial['continuation']['token']}/continue", json={"retry": True})
    assert response.status_code == 200, response.text
    final = response.json()
    assert final["status"] == "selected"
    assert final["solutions"] == initial["solutions"]
    assert final["reviews"][0] == initial["reviews"][0]
    assert final["reviews"][2] == initial["reviews"][2]
    assert final["winner"]["id"] == "solution_2"
    assert final["winner"]["text"] == SCENARIOS["leader-missing"]["outputs"]["solution_2"]["text"]
    assert final["decision"]["valid_vote_count"] == 1
    assert len(final["decision"]["audit"]) == 1
    assert final["decision"]["eligible_reviewer_ids"] == ["reviewer_2"]
    providers.complete.assert_not_called()
