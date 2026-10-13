"""Small end-to-end checks using the real engine and fake provider responses."""
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from services.orchestrator import providers
from services.orchestrator.models import RunConfig
from services.orchestrator.policy_compiler import compile_config
from services.orchestrator.engine_bridge import open_ballot
from services.orchestrator.server import app

client = TestClient(app)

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
    result = client.post("/api/runs", json=payload(2, 2)).json()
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
    result=client.post('/api/runs',json=body).json()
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
    result=client.post('/api/runs',json=body).json()
    assert result['status']=='incomplete'
    assert result['winner'] is None
    assert result['decision']['missing_reviewer_ids']==['reviewer_2']
