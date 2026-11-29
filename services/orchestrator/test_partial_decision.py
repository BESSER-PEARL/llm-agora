import pytest
from fastapi.testclient import TestClient

from confident_answers import providers, run
from services.orchestrator.server import app
from services.orchestrator.test_run import payload, fake_run, choice

client = TestClient(app)
FAILURE = providers.ProviderError("Unavailable reviewer")


@pytest.fixture(autouse=True)
def clear_state():
    run._continuations.clear()
    yield
    run._continuations.clear()


@pytest.mark.parametrize("strategy,votes,ratio,winner,reason", [
    ("plurality", ["solution_1", "solution_1", FAILURE], None, "solution_1", "threshold_met"),
    ("plurality", ["solution_1", "solution_2", FAILURE], None, None, "tie"),
    ("majority", ["solution_1", "solution_1", "solution_2", FAILURE], 0.5, "solution_1", "threshold_met"),
    ("absolute_majority", ["solution_1", "solution_1", "solution_2", FAILURE], 0.5, None, "threshold_not_met"),
    ("absolute_majority", ["solution_1", "solution_1", "solution_1", FAILURE], 0.5, "solution_1", "threshold_met"),
    ("majority", [None, FAILURE], 0.5, None, "insufficient_participation"),
    ("plurality", [FAILURE, FAILURE], None, None, "insufficient_participation"),
])
def test_partial_decision_uses_available_votes_without_finalizing(monkeypatch, strategy, votes, ratio, winner, reason):
    calls = fake_run(monkeypatch, [vote if isinstance(vote, Exception) else choice(vote) for vote in votes])
    body = payload(2, len(votes))
    body["config"].update(strategy=strategy)
    if ratio is not None:
        body["config"]["ratio"] = ratio
    response = client.post("/api/runs", json=body)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "incomplete"
    assert result["winner"] is None
    assert result["decision"]["status"] == "pending"
    assert result["decision"]["closed_at"] is None
    partial = result["partialDecision"]
    assert (partial["winner"]["id"] if partial["winner"] else None) == winner
    assert partial["reason"] == reason
    assert partial["counts"] == result["decision"]["counts"]
    assert partial["missingReviewerIds"] == result["decision"]["missing_reviewer_ids"]
    assert partial["abstainedReviewerIds"] == result["decision"]["abstained_reviewer_ids"]
    assert "closed_at" not in partial and "deadline_at" not in partial
    assert result["reviewRecovery"]
    assert len(calls) == 2 + len(votes)


def test_missing_leader_does_not_allow_advisory_votes_to_pick_partial_winner(monkeypatch):
    fake_run(monkeypatch, [choice("solution_1"), FAILURE])
    body = payload(2, 2)
    body["config"].update(strategy="leader_driven", leaderId="reviewer_2")
    result = client.post("/api/runs", json=body).json()
    assert result["partialDecision"]["winner"] is None
    assert result["partialDecision"]["validVoteCount"] == 0
    assert result["partialDecision"]["missingReviewerIds"] == ["reviewer_2"]


def test_rerun_can_change_partial_winner_without_regenerating_answers(monkeypatch):
    calls = fake_run(monkeypatch, [choice("solution_1"), FAILURE])
    body = payload(2, 2)
    first = client.post("/api/runs", json=body).json()
    assert first["partialDecision"]["winner"]["id"] == "solution_1"
    replacement_calls = fake_run(monkeypatch, [choice("solution_2"), choice("solution_2")])
    final = client.post(f"/api/runs/{first['reviewRecovery']['token']}/reviews", json={
        "reviewers": body["config"]["reviewers"], "credentials": body["credentials"]}).json()
    assert final["winner"]["id"] == "solution_2"
    assert "partialDecision" not in final
    assert final["solutions"] == first["solutions"]
    assert len(calls) == 4 and len(replacement_calls) == 2
