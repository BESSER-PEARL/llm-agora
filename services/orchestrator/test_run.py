"""Small end-to-end checks using the real engine and fake provider responses."""
import asyncio
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from unittest.mock import AsyncMock

import httpx
import pytest
from services.orchestrator.testing import SessionClient as TestClient

from confident_answers import engine_bridge, run, store
from services.orchestrator import providers
from services.orchestrator.models import RunConfig
from services.orchestrator.policy_compiler import compile_config
from services.orchestrator.engine_bridge import open_ballot
from services.orchestrator.server import app

client = TestClient(app)
continuations = app.state.security.continuations


def test_http_run_accepts_more_agents_than_the_ui(monkeypatch):
    fake_run(monkeypatch, [choice("solution_12")] * 13)
    response = client.post("/api/runs", json=payload(solutions=12, reviewers=13))
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "selected"
    assert result["winner"]["id"] == "solution_12"
    assert len(result["solutions"]) == 12
    assert len(result["reviews"]) == 13


def payload(solutions=3, reviewers=4):
    def agents(kind, count):
        return [{"id": f"{kind}_{i + 1}", "provider": "openai", "model": f"{kind}-{i + 1}"}
                for i in range(count)]
    return {"config": {"schemaVersion": "1.0", "prompt": "Plan a trip", "criteria": "",
        "solutions": agents("solution", solutions), "reviewers": agents("reviewer", reviewers),
        "strategy": "plurality"}, "credentials": {"openai": "sk-test-private"}}

def fake_run(monkeypatch, choices, failed_solutions=()):
    observed = []
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        observed.append((model, prompt, instructions))
        if model in failed_solutions:
            raise providers.ProviderError("Model unavailable")
        if not reviewer:
            return f"Original answer from {model}"
        choice = choices[int(model.split("-")[1]) - 1]
        if isinstance(choice, Exception):
            raise choice
        if isinstance(choice, dict):
            return json.dumps(choice)
        return choice
    monkeypatch.setattr(providers, "complete", complete)
    return observed

def choice(candidate):
    return {"candidateId": candidate, "rationale": "Best fit for the criteria"}


def imported_policy():
    return (Path(__file__).resolve().parents[2] / "fixtures/governance.txt").read_text(encoding="utf-8")


def imported_run(source, *, solutions=2, reviewers=3):
    body = payload(solutions, reviewers)
    body["config"].update(strategy="imported", governancePolicy=source)
    return body


@pytest.mark.parametrize("prefix", ["", "\ufeff"], ids=["raw", "utf8-bom"])
def test_imported_governance_controls_the_ballot(monkeypatch, prefix):
    source = prefix + imported_policy()
    calls = fake_run(monkeypatch, [choice("solution_2"), choice(None), choice(None)])
    validation = client.post("/api/governance/validate", json={
        "governancePolicy": source, "solutionCount": 2, "reviewerCount": 3,
    })
    assert validation.status_code == 200, validation.text
    assert validation.json() == {"policyId": "review_answers", "minimumParticipants": 2,
                                 "reviewerIds": ["reviewer_1", "reviewer_2", "reviewer_3"],
                                 "solutionCount": 2, "minimumReviewerCount": 3}
    assert not calls

    response = client.post("/api/runs", json=imported_run(source))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["decision"]["policy_id"] == "review_answers"
    assert result["reason"] == "insufficient_participation"
    assert result["winner"] is None
    assert all("review_answers" not in prompt for _, prompt, _ in calls)


def test_governance_validation_infers_solution_count_and_required_reviewer_slots():
    source = imported_policy().replace("reviewer_3", "reviewer_5").replace(
        "Participant list: reviewer_1, reviewer_2, reviewer_5", "Participant list: reviewer_2, reviewer_5")
    response = client.post("/api/governance/validate", json={"governancePolicy": source})
    assert response.status_code == 200, response.text
    assert response.json() == {"policyId": "review_answers", "reviewerIds": ["reviewer_2", "reviewer_5"],
                               "minimumParticipants": 2, "solutionCount": 2, "minimumReviewerCount": 5}
    incompatible = client.post("/api/governance/validate", json={"governancePolicy": source, "reviewerCount": 4})
    assert incompatible.status_code == 400


@pytest.mark.parametrize(("old_id", "new_id", "detail"), [
    ("solution_2", "solution_3", "consecutive solution IDs"),
    ("reviewer_3", "reviewer_10", "reviewer_1 through reviewer_9"),
])
def test_governance_validation_requires_agent_ids_the_web_app_can_configure(old_id, new_id, detail):
    source = imported_policy().replace(old_id, new_id)
    response = client.post("/api/governance/validate", json={"governancePolicy": source})
    assert response.status_code == 400, response.text
    assert detail in response.json()["detail"]


@pytest.mark.parametrize(("change", "error"), [
    (lambda source: source.replace("ratio: 0.6", "ratio: x"), "line 14"),
    (lambda source: source.replace("ElementList: solution_1, solution_2", "BooleanDecision"), "ElementList"),
    (lambda source: source.replace("ElementList: solution_1, solution_2", "ElementList: solution_1"), "configured solution IDs"),
    (lambda source: source.replace("ElementList: solution_1, solution_2", "ElementList: solution_1, solution_2, solution_1"), "only once"),
    (lambda source: f"```govdsl\n{source}```\n", "Governance DSL syntax error at line 1"),
    (lambda source: source + source[source.index("MajorityPolicy"):], "one standalone decision policy"),
])
def test_invalid_governance_is_rejected_before_provider_calls(monkeypatch, change, error):
    calls = fake_run(monkeypatch, [])
    source = change(imported_policy())
    validation = client.post("/api/governance/validate", json={
        "governancePolicy": source, "solutionCount": 2, "reviewerCount": 3,
    })
    response = client.post("/api/runs", json=imported_run(source))
    for rejected in (validation, response):
        assert rejected.status_code == 400, rejected.text
        assert error in rejected.json()["detail"]
    assert not calls


def test_imported_policy_survives_candidate_failure_and_review_recovery(monkeypatch):
    source = imported_policy().replace("(Agent) solution_2,", "(Agent) solution_2, (Agent) solution_3,").replace(
        "ElementList: solution_1, solution_2", "ElementList: solution_1, solution_2, solution_3")
    fake_run(monkeypatch, [choice("solution_2"), choice("solution_2"), providers.ProviderError("Unavailable")],
             failed_solutions={"solution-3"})
    body = imported_run(source, solutions=3)
    response = client.post("/api/runs", json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "incomplete"
    assert result["partialDecision"]["winner"]["id"] == "solution_2"
    assert set(result["decision"]["counts"]) == {"solution_1", "solution_2"}
    path = f"/api/runs/{result['reviewRecovery']['token']}/reviews"
    assert client.post(path, json={"reviewers": body["config"]["reviewers"][:2]}).status_code == 400
    calls = fake_run(monkeypatch, [choice("solution_2"), choice("solution_2"), choice("solution_1")])
    rerun = client.post(path, json={"reviewers": body["config"]["reviewers"], "credentials": body["credentials"]})
    assert rerun.status_code == 200, rerun.text
    recovered = rerun.json()
    assert recovered["winner"]["id"] == "solution_2"
    assert recovered["decision"]["policy_id"] == "review_answers"
    assert len(calls) == 3 and all(model.startswith("reviewer-") for model, _, _ in calls)


def test_imported_deadline_excludes_late_reviews(monkeypatch):
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    now = start

    class Clock:
        @staticmethod
        def now(tz):
            return now.astimezone(tz)

    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        nonlocal now
        if not reviewer:
            return f"Answer from {model}"
        if model == "reviewer-3":
            now = start + timedelta(days=1, seconds=1)
        return json.dumps(choice("solution_2"))

    monkeypatch.setattr(run, "datetime", Clock)
    monkeypatch.setattr(engine_bridge, "datetime", Clock)
    monkeypatch.setattr(providers, "complete", complete)
    source = imported_policy().replace("MinParticipants: 2", "Deadline: 1 days\n        MinParticipants: 2")
    response = client.post("/api/runs", json=imported_run(source))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["decision"]["closure_reason"] == "deadline"
    assert result["decision"]["missing_reviewer_ids"] == ["reviewer_3"]
    assert result["winner"]["id"] == "solution_2"
    assert result["reviews"][2]["error"] == "Review arrived after the governance deadline"


def decline_if_requested(result):
    if "continuation" not in result:
        return result
    response = client.post(f"/api/runs/{result['continuation']['token']}/continue", json={"retry": False})
    assert response.status_code == 200, response.text
    return response.json()

def test_plurality_policy_can_be_reloaded_without_a_strategy():
    configured = RunConfig.model_validate(payload(4, 5)["config"])
    dsl = compile_config(configured)
    assert "MajorityPolicy choose_answer" in dsl
    assert "DecisionType as ElementList:" in dsl
    assert "ratio: 0.0" in dsl
    assert "MinParticipants: 5" in dsl
    assert configured.ratio is None
    candidates = {agent.id for agent in configured.solutions}
    reviewers = {agent.id for agent in configured.reviewers}
    ballot = open_ballot(dsl, candidates, reviewers, "reloaded-run")
    from governance.engine.choice_voting import ChoiceVote
    from datetime import datetime, timezone
    for reviewer, candidate in zip(sorted(reviewers),
                                   ["solution_1", "solution_1", "solution_2", "solution_3", "solution_4"]):
        ballot.cast(ChoiceVote(reviewer, candidate, datetime.now(timezone.utc), "Best fit"))
    decision = ballot.evaluate(as_of=datetime.now(timezone.utc)).to_dict()
    assert decision["status"] == "selected"
    assert decision["winner_element_id"] == "solution_1"

def test_plurality_selects_a_unique_winner_below_half(monkeypatch):
    fake_run(monkeypatch, [choice("solution_1"), choice("solution_1"),
                           choice("solution_2"), choice("solution_3"), choice("solution_4")])
    response = client.post("/api/runs", json=payload(4, 5))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "selected"
    assert result["reason"] == "threshold_met"
    assert result["decision"]["counts"] == {"solution_1": 2, "solution_2": 1, "solution_3": 1, "solution_4": 1}
    assert result["decision"]["winner_element_id"] == "solution_1"
    assert result["winner"]["text"] == "Original answer from solution-1"

def test_engine_selects_plurality_and_preserves_original_answer(monkeypatch):
    observed = fake_run(monkeypatch, [choice("solution_1"), choice("solution_1"),
                                     choice("solution_2"), choice("solution_3")])
    response = client.post("/api/runs", json=payload())
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "selected"
    assert result["decision"]["counts"] == {"solution_1": 2, "solution_2": 1, "solution_3": 1}
    assert result["winner"]["text"] == "Original answer from solution-1"
    assert len(result["decision"]["audit"]) == 4
    assert "sk-test-private" not in response.text
    assert "credentials" not in result["config"]
    reviews = [json.loads(prompt) for model, prompt, _ in observed if model.startswith("reviewer")]
    assert all(review["candidates"][0] == {"id": "solution_1", "answer": "Original answer from solution-1"} for review in reviews)
    assert all("Do not claim" in review["criteria"] for review in reviews)
    assert all("provider" not in candidate and "model" not in candidate for review in reviews for candidate in review["candidates"])

def test_tie_is_not_arbitrarily_resolved(monkeypatch):
    fake_run(monkeypatch, [choice("solution_1"), choice("solution_2")])
    result = client.post("/api/runs", json=payload(2, 2)).json()
    assert result["status"] == "no_decision"
    assert result["reason"] == "tie"
    assert result["winner"] is None

@pytest.mark.parametrize("invalid", [
    "not JSON", choice("nonexistent"), {"candidateId": True, "rationale": "Wrong type"},
    {"candidateId": "solution_1", "rationale": "   "},
    '{"candidateId":"solution_1","candidateId":"solution_2","rationale":"Duplicate"}',
    providers.ProviderError("Reviewer timed out"),
])
def test_failed_or_invalid_reviews_remain_missing_not_fake_abstentions(monkeypatch, invalid):
    fake_run(monkeypatch, [choice("solution_1"), invalid])
    result = decline_if_requested(client.post("/api/runs", json=payload(2, 2)).json())
    assert result["status"] == "incomplete"
    assert result["decision"]["status"] == "pending"
    assert result["decision"]["valid_vote_count"] == 1
    assert result["decision"]["missing_reviewer_ids"] == ["reviewer_2"]
    assert result["decision"]["abstained_reviewer_ids"] == []
    assert result["winner"] is None

def test_explicit_abstention_does_not_satisfy_full_quorum(monkeypatch):
    fake_run(monkeypatch, [choice("solution_1"), choice(None)])
    result = client.post("/api/runs", json=payload(2, 2)).json()
    assert result["reason"] == "insufficient_participation"
    assert result["decision"]["abstained_reviewer_ids"] == ["reviewer_2"]
    assert result["decision"]["missing_reviewer_ids"] == []

def test_failed_solution_is_not_an_available_candidate(monkeypatch):
    observed = fake_run(monkeypatch, [choice("solution_2")], ("solution-1",))
    result = client.post("/api/runs", json=payload(3, 1)).json()
    assert result["status"] == "selected"
    assert set(result["decision"]["counts"]) == {"solution_2", "solution_3"}
    prompt = json.loads(observed[-1][1])
    assert [candidate["id"] for candidate in prompt["candidates"]] == ["solution_2", "solution_3"]

def test_too_few_answers_does_not_call_reviewers(monkeypatch):
    observed = fake_run(monkeypatch, [], ("solution-1",))
    result = client.post("/api/runs", json=payload(2, 2)).json()
    assert result["status"] == "failed"
    assert result["decision"] is None
    assert len(observed) == 2

def test_missing_credentials_rejected_before_any_provider_call(monkeypatch):
    complete = AsyncMock()
    monkeypatch.setattr(providers, "complete", complete)
    body = payload()
    body["credentials"] = {}
    assert client.post("/api/runs", json=body).status_code == 400
    complete.assert_not_called()

def test_invalid_config_cannot_echo_a_key_or_make_calls(monkeypatch):
    complete = AsyncMock()
    monkeypatch.setattr(providers, "complete", complete)
    body = payload()
    body["config"]["strategy"] = "unsupported"
    response = client.post("/api/runs", json=body)
    assert response.status_code == 422
    assert "sk-test-private" not in response.text
    complete.assert_not_called()

def test_candidate_policy_must_match_the_actual_run():
    configured = RunConfig.model_validate(payload()["config"])
    with pytest.raises(ValueError, match="differ"):
        open_ballot(compile_config(configured), {"solution_1"}, {"reviewer_1"}, "run")

def test_health_and_removed_simulator_route():
    response = client.get("/api/health")
    assert response.json()["engine"]["available"] is True
    assert client.post("/api/simulations", json={}).status_code == 404

@pytest.mark.parametrize("provider,path,data", [
    ("openai", "/v1/responses", {"status": "completed", "output": [{"content": [{"type": "output_text", "text": "Answer"}]}]}),
    ("anthropic", "/v1/messages", {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Answer"}]}),
    ("ollama", "/api/chat", {"done": True, "done_reason": "stop", "message": {"content": "Answer"}}),
    ("litellm", "/v1/chat/completions", {"choices": [{"finish_reason": "stop", "message": {"content": "Answer"}}]}),
])
def test_provider_http_contracts(provider, path, data):
    import asyncio
    def respond(request):
        assert request.url.path == path
        body = json.loads(request.content)
        assert body["model"] == "test"
        if provider == "openai":
            assert body["store"] is False
        assert request.headers.get("x-api-key" if provider == "anthropic" else "authorization") == ("secret" if provider == "anthropic" else "Bearer secret")
        return httpx.Response(200, json=data)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            return await providers.complete(http, provider, "test", "secret", "Question", "Criteria")
    assert asyncio.run(run()) == "Answer"

@pytest.mark.parametrize("data", [[], {"choices": "wrong"}, {"choices": [{"finish_reason": "stop", "message": None}]}])
def test_malformed_provider_responses_are_safe_errors(data):
    import asyncio
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=data))) as http:
            await providers.complete(http, "litellm", "test", "secret", "Question", "Criteria")
    with pytest.raises(providers.ProviderError):
        asyncio.run(run())


@pytest.mark.parametrize('strategy,ratio,choices,winner,reason', [
    ('majority',0.5,['solution_1','solution_1','solution_2','solution_3'],None,'threshold_not_met'),
    ('majority',0.49,['solution_1','solution_1','solution_2','solution_3'],'solution_1','threshold_met'),
    ('majority',1,['solution_1']*4,'solution_1','threshold_met'),
    ('majority',0.5,['solution_1','solution_1',None,None],'solution_1','threshold_met'),
    ('absolute_majority',0.5,['solution_1','solution_1',None,None],None,'threshold_not_met'),
    ('absolute_majority',0.5,['solution_1']*3+[None],'solution_1','threshold_met'),
    ('majority',0,['solution_1','solution_1','solution_2','solution_2'],None,'tie'),
])
def test_threshold_policies_through_the_packaged_engine(monkeypatch,strategy,ratio,choices,winner,reason):
    fake_run(monkeypatch,[choice(c) for c in choices])
    body=payload(); body['config'].update(strategy=strategy,ratio=ratio)
    response=client.post('/api/runs',json=body)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['decision']['winner_element_id']==winner
    assert result['reason']==reason
    if winner: assert result['winner']['text']==f"Original answer from solution-{winner[-1]}"


def test_leader_overrides_advisory_reviews_without_exposing_identity(monkeypatch):
    observed=fake_run(monkeypatch,[choice('solution_1'),choice('solution_2'),choice('solution_1')])
    body=payload(2,3); body['config'].update(strategy='leader_driven',leaderId='reviewer_2')
    result=client.post('/api/runs',json=body).json()
    assert result['winner']['id']=='solution_2'
    assert result['decision']['eligible_reviewer_ids']==['reviewer_2']
    assert len(result['reviews'])==3
    assert all('leader' not in prompt.lower() for model,prompt,_ in observed if model.startswith('reviewer'))

@pytest.mark.parametrize('leader_response',[choice(None),'bad JSON'])
def test_leader_abstention_or_failure_never_uses_advisory_votes(monkeypatch,leader_response):
    fake_run(monkeypatch,[choice('solution_1'),leader_response])
    body=payload(2,2); body['config'].update(strategy='leader_driven',leaderId='reviewer_2')
    result=decline_if_requested(client.post('/api/runs',json=body).json())
    assert result['winner'] is None
    assert result['status']==('no_decision' if isinstance(leader_response,dict) else 'incomplete')

@pytest.mark.parametrize('changes',[
    {'strategy':'majority','ratio':-0.01}, {'strategy':'majority','ratio':1.01},
    {'strategy':'majority','ratio':True}, {'strategy':'plurality','ratio':0.5},
    {'strategy':'majority','leaderId':'reviewer_1'}, {'strategy':'leader_driven'},
    {'strategy':'leader_driven','leaderId':'solution_1'}, {'strategy':'leader_driven','leaderId':'reviewer_5'},
    {'strategy':'leader_driven','leaderId':'reviewer_1','ratio':0.5},
])
def test_policy_parameters_rejected_before_model_calls(monkeypatch,changes):
    complete=AsyncMock(); monkeypatch.setattr(providers,'complete',complete)
    body=payload(); body['config'].update(changes)
    response=client.post('/api/runs',json=body)
    assert response.status_code==422
    assert 'sk-test-private' not in response.text
    complete.assert_not_called()

@pytest.mark.parametrize('strategy',['majority','absolute_majority'])
def test_threshold_policies_keep_invalid_reviews_missing(monkeypatch,strategy):
    fake_run(monkeypatch,[choice('solution_1'),'invalid'])
    body=payload(2,2); body['config']['strategy']=strategy
    result=decline_if_requested(client.post('/api/runs',json=body).json())
    assert result['status']=='incomplete'
    assert result['winner'] is None
    assert result['decision']['missing_reviewer_ids']==['reviewer_2']


def test_invalid_completed_reviews_require_confirmation_after_the_whole_first_round(monkeypatch):
    from governance.engine.choice_voting import ChoiceBallot
    evaluate = ChoiceBallot.evaluate
    evaluations = []
    def track(ballot, **kwargs):
        evaluations.append(ballot)
        return evaluate(ballot, **kwargs)
    monkeypatch.setattr(ChoiceBallot, "evaluate", track)
    observed = fake_run(monkeypatch, ["invalid completed answer", choice("solution_1"),
                                     providers.ProviderError("Request failed")])
    initial = client.post("/api/runs", json=payload(2, 3)).json()
    assert initial["status"] == "awaiting_review_confirmation"
    assert initial["reason"] == "invalid_reviews"
    assert initial["decision"] is None and initial["winner"] is None
    assert initial["continuation"]["reviewerIds"] == ["reviewer_1"]
    assert len(observed) == 5
    assert [review["status"] for review in initial["reviews"]] == ["invalid", "voted", "failed"]
    assert all(len(review["attempts"]) == 1 for review in initial["reviews"])
    assert evaluations == []
    final = decline_if_requested(initial)
    assert len(evaluations) == 2  # Authoritative pending ballot and separate partial preview.
    assert len(observed) == 5
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_1", "reviewer_3"]
    assert final["decision"]["abstained_reviewer_ids"] == []


def test_approved_retry_only_calls_invalid_reviewers_and_preserves_server_owned_outputs(monkeypatch):
    calls = []
    counts = Counter()
    invalid = "Private malformed reviewer output; do not replay this"
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        calls.append((provider, model, key, prompt, instructions, reviewer))
        counts[model] += 1
        if not reviewer:
            return f"Original answer from {model}"
        if model == "reviewer-3":
            raise providers.ProviderRefusal("Reviewer refused the request")
        if model in ("reviewer-2", "reviewer-4") and counts[model] == 1:
            return invalid
        return json.dumps(choice(None if model == "reviewer-5" else "solution_1"))
    monkeypatch.setattr(providers, "complete", complete)
    body = payload(2, 5)
    for reviewer, provider in zip(body["config"]["reviewers"], ["openai", "anthropic", "ollama", "litellm", "openai"]):
        reviewer["provider"] = provider
    body["credentials"]["anthropic"] = "secret-first-anthropic"
    initial = client.post("/api/runs", json=body).json()
    assert initial["continuation"]["reviewerIds"] == ["reviewer_2", "reviewer_4"]
    assert counts == {model: 1 for model in ["solution-1", "solution-2", *[f"reviewer-{i}" for i in range(1, 6)]]}
    assert "sk-test-private" not in repr(continuations._items)
    assert "secret-first-anthropic" not in repr(continuations._items)
    assert invalid not in repr(continuations._items)
    response = client.post(f"/api/runs/{initial['continuation']['token']}/continue",
        json={"retry": True, "credentials": {"anthropic": "secret-retry-anthropic"}})
    assert response.status_code == 200, response.text
    final = response.json()
    assert "continuation" not in final
    assert final["id"] == initial["id"] and final["config"] == initial["config"]
    assert final["solutions"] == initial["solutions"]
    for index in (0, 2, 4):
        assert final["reviews"][index] == initial["reviews"][index]
    assert [call[1] for call in calls[7:]] == ["reviewer-2", "reviewer-4"]
    for retried in calls[7:]:
        original = next(call for call in calls[:7] if call[1] == retried[1])
        assert retried[0:2] == original[0:2]
        assert retried[3] == original[3]
        assert retried[4].startswith(original[4]) and retried[4] != original[4]
        assert invalid not in retried[3] + retried[4]
        assert retried[2] == ("secret-retry-anthropic" if retried[0] == "anthropic" else "")
    assert all(len(final["reviews"][i]["attempts"]) == 2 for i in (1, 3))
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_3"]
    assert final["decision"]["abstained_reviewer_ids"] == ["reviewer_5"]
    assert final["decision"]["counts"] == {"solution_1": 3, "solution_2": 0}
    assert "secret-" not in response.text and invalid not in response.text


def test_declining_requires_no_credentials_or_provider_access(monkeypatch):
    observed = fake_run(monkeypatch, [choice("solution_1"), "invalid"])
    initial = client.post("/api/runs", json=payload(2, 2)).json()
    def forbidden(*args, **kwargs):
        raise AssertionError("Declining crossed the provider boundary")
    monkeypatch.setattr(providers, "complete", forbidden)
    monkeypatch.setattr(providers, "validate_credentials", forbidden)
    monkeypatch.setattr(httpx, "AsyncClient", forbidden)
    final = decline_if_requested(initial)
    assert final["solutions"] == initial["solutions"] and final["reviews"] == initial["reviews"]
    assert final["decision"]["valid_vote_count"] == 1
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_2"]
    assert final["decision"]["abstained_reviewer_ids"] == []
    assert len(observed) == 4 and "continuation" not in final


def test_missing_retry_credentials_do_not_spend_the_attempt_or_prevent_declining(monkeypatch):
    observed = fake_run(monkeypatch, ["invalid"])
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    path = f"/api/runs/{initial['continuation']['token']}/continue"
    response = client.post(path, json={"retry": True})
    assert response.status_code == 400
    assert len(observed) == 3
    final = decline_if_requested(initial)
    assert len(final["reviews"][0]["attempts"]) == 1
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_1"]


def test_one_approved_invalid_recovery_exhausts_the_budget(monkeypatch):
    observed = fake_run(monkeypatch, ["still invalid"])
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    path = f"/api/runs/{initial['continuation']['token']}/continue"
    response = client.post(path, json={"retry": True, "credentials": payload()["credentials"]})
    assert response.status_code == 200, response.text
    final = response.json()
    assert final["status"] == "incomplete" and "continuation" not in final
    assert [attempt["status"] for attempt in final["reviews"][0]["attempts"]] == ["invalid", "invalid"]
    assert final["decision"]["missing_reviewer_ids"] == ["reviewer_1"]
    assert final["decision"]["abstained_reviewer_ids"] == []
    assert client.post(path, json={"retry": True, "credentials": payload()["credentials"]}).status_code in (404, 410)
    assert client.post(path, json={"retry": False}).status_code in (404, 410)
    assert len(observed) == 4


def test_parallel_confirmations_cannot_duplicate_a_provider_request(monkeypatch):
    # Exercise atomic token consumption independently of admission limiting.
    app.state.security.settings = replace(app.state.security.settings, session_concurrency=2)
    started, release = Event(), Event()
    counts = Counter()
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        counts[model] += 1
        if not reviewer:
            return "Original answer"
        if counts[model] == 1:
            return "invalid"
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        return json.dumps(choice("solution_1"))
    monkeypatch.setattr(providers, "complete", complete)
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    path = f"/api/runs/{initial['continuation']['token']}/continue"
    body = {"retry": True, "credentials": payload()["credentials"]}
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(client.post, path, json=body)
        try:
            assert started.wait(5)
            assert client.post(path, json=body).status_code in (404, 410)
        finally:
            release.set()
        assert first.result(5).status_code == 200
    assert counts == {"solution-1": 1, "solution-2": 1, "reviewer-1": 2}


@pytest.mark.parametrize("extra", ["config", "reviews", "votes", "winner", "reviewerIds"])
def test_continuation_rejects_client_supplied_authoritative_inputs(monkeypatch, extra):
    fake_run(monkeypatch, ["invalid"])
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    path = f"/api/runs/{initial['continuation']['token']}/continue"
    response = client.post(path, json={"retry": True, extra: "private-untrusted-input"})
    assert response.status_code == 422
    assert "private-untrusted-input" not in response.text
    assert decline_if_requested(initial)["decision"]["missing_reviewer_ids"] == ["reviewer_1"]


@pytest.mark.parametrize("retry", ["true", "false", 1, 0, None])
def test_continuation_requires_an_explicit_boolean_choice(monkeypatch, retry):
    fake_run(monkeypatch, ["invalid"])
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    path = f"/api/runs/{initial['continuation']['token']}/continue"
    assert client.post(path, json={"retry": retry}).status_code == 422
    assert decline_if_requested(initial)["status"] == "incomplete"


def test_continuation_is_mode_scoped_and_cannot_be_reused_after_declining(monkeypatch):
    fake_run(monkeypatch, ["invalid"])
    initial = client.post("/api/runs", json=payload(2, 1)).json()
    token = initial["continuation"]["token"]
    assert client.post(f"/api/demo/runs/{token}/continue", json={"retry": True}).status_code in (404, 410)
    decline_if_requested(initial)
    assert client.post(f"/api/runs/{token}/continue", json={"retry": True}).status_code in (404, 410)


def test_temporary_continuations_expire_and_have_a_bounded_capacity(monkeypatch):
    fake_run(monkeypatch, ["invalid"])
    now = [100.0]
    monkeypatch.setattr(store, "monotonic", lambda: now[0])
    monkeypatch.setattr(continuations, "capacity", 2)
    monkeypatch.setattr(continuations, "owner_capacity", 2)
    first = client.post("/api/runs", json=payload(2, 1)).json()["continuation"]["token"]
    second = client.post("/api/runs", json=payload(2, 1)).json()["continuation"]["token"]
    third = client.post("/api/runs", json=payload(2, 1)).json()["continuation"]["token"]
    assert len(continuations._items) == 2
    assert client.post(f"/api/runs/{first}/continue", json={"retry": False}).status_code in (404, 410)
    assert client.post(f"/api/runs/{second}/continue", json={"retry": False}).status_code == 200
    now[0] += continuations.ttl_seconds + 1
    assert client.post(f"/api/runs/{third}/continue", json={"retry": False}).status_code in (404, 410)
    assert not continuations._items
