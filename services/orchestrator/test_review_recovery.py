"""Review-only reruns keep server-owned answers and never regenerate solutions."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import pytest
from confident_answers import providers, store
from services.orchestrator.server import app
from services.orchestrator.testing import SessionClient

client = SessionClient(app)


def initial_body():
    return {"config": {"prompt": "Original question", "criteria": "Original criteria",
        "solutions": [{"id": f"solution_{i}", "provider": "openai", "model": f"solution-{i}"} for i in (1, 2)],
        "reviewers": [{"id": "reviewer_1", "provider": "openai", "model": "unavailable"}]},
        "credentials": {"openai": "original-secret"}}


def replacement():
    return {"reviewers": [{"id": "reviewer_1", "provider": "anthropic", "model": "replacement"}],
            "credentials": {"anthropic": "replacement-secret"}}


def install_provider(monkeypatch, *, initial_review="failed", replacement_review="valid"):
    calls = []
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        calls.append((provider, model, key, prompt, reviewer))
        if not reviewer:
            return f"Saved answer from {model}"
        kind = replacement_review if model == "replacement" else initial_review
        if kind == "failed":
            raise providers.ProviderError("Provider unavailable")
        if kind == "invalid":
            return "invalid JSON"
        return json.dumps({"candidateId": "solution_2", "rationale": "Best fit"})
    monkeypatch.setattr(providers, "complete", complete)
    return calls


def failed_run():
    response = client.post("/api/runs", json=initial_body())
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "incomplete"
    return result


def path(result):
    return f"/api/runs/{result['reviewRecovery']['token']}/reviews"


def test_reconfigured_review_uses_only_new_keys_and_preserved_answers(monkeypatch):
    calls = install_provider(monkeypatch)
    first = failed_run()
    response = client.post(path(first), json=replacement())
    assert response.status_code == 200, response.text
    final = response.json()
    assert final["status"] == "selected"
    assert final["id"] == first["id"]
    assert final["solutions"] == first["solutions"]
    assert final["winner"]["text"] == "Saved answer from solution-2"
    assert final["reviewRound"] == 2
    assert len(calls) == 4
    assert calls[-1][:3] == ("anthropic", "replacement", "replacement-secret")
    assert calls[-1][-1] is True
    prompt = json.loads(calls[-1][3])
    assert prompt["question"] == "Original question" and prompt["criteria"] == "Original criteria"
    assert prompt["candidates"] == [{"id": item["id"], "answer": item["text"]} for item in first["solutions"]]
    assert "original-secret" not in response.text and "replacement-secret" not in response.text
    assert "reviewRecovery" not in final
    assert client.post(path(first), json=replacement()).status_code == 410


@pytest.mark.parametrize("extra", ["solutions", "config", "prompt", "criteria", "votes", "winner"])
def test_client_cannot_replace_answers_or_governance(monkeypatch, extra):
    calls = install_provider(monkeypatch)
    first = failed_run()
    response = client.post(path(first), json={**replacement(), extra: "private-injected"})
    assert response.status_code == 422
    assert "private-injected" not in response.text and len(calls) == 3
    assert client.post(path(first), json=replacement()).status_code == 200


def test_missing_credentials_do_not_consume_recovery(monkeypatch):
    calls = install_provider(monkeypatch)
    first = failed_run()
    assert client.post(path(first), json={"reviewers": replacement()["reviewers"]}).status_code == 400
    assert len(calls) == 3
    assert client.post(path(first), json=replacement()).status_code == 200


def test_invalid_leader_reconfiguration_does_not_consume_token(monkeypatch):
    install_provider(monkeypatch)
    body = initial_body()
    body["config"].update(strategy="leader_driven", leaderId="reviewer_2")
    body["config"]["reviewers"].append({**body["config"]["reviewers"][0], "id": "reviewer_2"})
    first = client.post("/api/runs", json=body).json()
    assert client.post(path(first), json=replacement()).status_code == 422
    updated = replacement()
    updated["reviewers"].append({**updated["reviewers"][0], "id": "reviewer_2"})
    assert client.post(path(first), json=updated).json()["status"] == "selected"


def test_review_failure_can_be_reconfigured_again(monkeypatch):
    calls = install_provider(monkeypatch, replacement_review="failed")
    first = failed_run()
    second = client.post(path(first), json=replacement()).json()
    assert second["status"] == "incomplete" and second["reviewRound"] == 2
    assert second["reviewRecovery"]["token"] != first["reviewRecovery"]["token"]
    third = client.post(path(second), json=replacement()).json()
    assert third["reviewRound"] == 3
    assert third["solutions"] == first["solutions"]
    assert len([call for call in calls if not call[-1]]) == 2


def test_formatting_retry_exhaustion_exposes_review_reconfiguration(monkeypatch):
    calls = install_provider(monkeypatch, initial_review="invalid")
    first = client.post("/api/runs", json=initial_body()).json()
    second = client.post(f"/api/runs/{first['continuation']['token']}/continue",
                         json={"retry": True, "credentials": initial_body()["credentials"]}).json()
    assert second["status"] == "incomplete" and second["reviewRecovery"]
    assert client.post(path(second), json=replacement()).json()["status"] == "selected"
    assert len([call for call in calls if not call[-1]]) == 2


def test_recovery_tokens_are_mode_scoped_and_expire(monkeypatch):
    install_provider(monkeypatch)
    now = [100.0]
    monkeypatch.setattr(store, "monotonic", lambda: now[0])
    first = failed_run()
    token = first["reviewRecovery"]["token"]
    assert client.post(f"/api/runs/{token}/continue", json={"retry": False}).status_code == 410
    assert client.post(f"/api/demo/runs/{token}/continue", json={"retry": False}).status_code == 410
    now[0] += app.state.security.continuations.ttl_seconds + 1
    assert client.post(path(first), json=replacement()).status_code == 410


def test_generation_failure_does_not_offer_review_rerun(monkeypatch):
    async def fail(*args, **kwargs):
        raise providers.ProviderError("Unavailable")
    monkeypatch.setattr(providers, "complete", fail)
    first = client.post("/api/runs", json=initial_body()).json()
    assert first["status"] == "failed" and "reviewRecovery" not in first


def test_concurrent_reruns_cannot_duplicate_reviewer_calls(monkeypatch):
    app.state.security.settings = replace(app.state.security.settings, session_concurrency=2)
    install_provider(monkeypatch)
    first = failed_run()
    started, release = Event(), Event()
    calls = []
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        assert reviewer
        calls.append(model)
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        return '{"candidateId":"solution_1","rationale":"Best fit"}'
    monkeypatch.setattr(providers, "complete", complete)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.post, path(first), json=replacement())
        try:
            assert started.wait(5)
            assert client.post(path(first), json=replacement()).status_code == 410
        finally:
            release.set()
        assert pending.result(5).status_code == 200
    assert calls == ["replacement"]
