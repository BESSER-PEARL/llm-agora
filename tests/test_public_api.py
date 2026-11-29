"""Reusable client behavior with artificial completions and the real engine."""
import asyncio
import json

import httpx
import pytest

from confident_answers import ConfidentAnswers, ContinuationError, ProviderError, RunConfig, RunResult


def config():
    return RunConfig(prompt="Choose a storage format", solutions=[
        {"id": f"solution_{i}", "provider": "ollama", "model": "test"} for i in (1, 2)],
        reviewers=[{"id": "reviewer_1", "provider": "ollama", "model": "test"}])


@pytest.mark.parametrize("strategy", ["plurality", "majority", "absolute_majority", "leader_driven"])
def test_library_runs_more_than_nine_agents_with_multidigit_ids(strategy):
    body = config().model_dump()
    body["solutions"] = [{"id": f"solution_{i}", "provider": "ollama", "model": "test"} for i in range(1, 13)]
    body["reviewers"] = [{"id": f"reviewer_{i}", "provider": "ollama", "model": "test"} for i in range(1, 16)]
    body["strategy"] = strategy
    if strategy == "leader_driven":
        body["leaderId"] = "reviewer_15"
    calls = []
    async def complete(agent, prompt, instructions, reviewer):
        calls.append(agent.id)
        return '{"candidateId":"solution_12","rationale":"Best fit"}' if reviewer else agent.id
    async def check():
        async with ConfidentAnswers(completion=complete) as client:
            result = await client.run(body)
            assert result.status == "selected"
            assert result.winner.id == "solution_12"
            assert len(result.solutions) == 12 and len(result.reviews) == 15
            assert len(calls) == 27 and len(set(calls)) == 27
    asyncio.run(check())


def test_large_configuration_has_no_schema_maximum_and_retains_minimums():
    schema = RunConfig.model_json_schema()["properties"]
    for group in ("solutions", "reviewers"):
        assert "maxItems" not in schema[group]
    body = config().model_dump()
    for group, kind in (("solutions", "solution"), ("reviewers", "reviewer")):
        body[group] = [{"id": f"{kind}_{i}", "provider": "ollama", "model": "test"} for i in range(1, 101)]
    assert len(RunConfig.model_validate(body).solutions) == 100
    body["solutions"] = body["solutions"][:1]
    with pytest.raises(ValueError):
        RunConfig.model_validate(body)


async def completion(agent, prompt, instructions, reviewer):
    return json.dumps({"candidateId": "solution_1", "rationale": "Best fit"}) if reviewer else "Use JSON"


def test_public_client_selects_typed_answer_and_serializes_without_credentials():
    async def check():
        async with ConfidentAnswers(credentials={"openai": "artificial-private"}, completion=completion) as client:
            result = await client.run(config().model_dump())
            assert isinstance(result, RunResult)
            assert result.status == "selected"
            assert result.answer == "Use JSON"
            assert result.winner.id == "solution_1"
            assert not result.needs_confirmation and result.token is None
            assert "artificial-private" not in result.model_dump_json()
            assert RunResult.model_validate_json(result.model_dump_json()).answer == "Use JSON"
        with pytest.raises(RuntimeError, match="closed"):
            await client.run(config())
    asyncio.run(check())


def test_retries_are_client_scoped_and_keep_successful_answers():
    calls = []
    async def invalid_once(agent, prompt, instructions, reviewer):
        calls.append(agent.id)
        if reviewer and calls.count(agent.id) == 1:
            return "invalid"
        return await completion(agent, prompt, instructions, reviewer)

    async def check():
        async with ConfidentAnswers(completion=invalid_once) as first, ConfidentAnswers(completion=completion) as second:
            result = await first.run(config())
            assert result.needs_confirmation
            with pytest.raises(ContinuationError):
                await second.continue_run(result.token, retry=True)
            final = await first.continue_run(result.token, retry=True)
            assert final.answer == "Use JSON"
            assert calls.count("solution_1") == calls.count("solution_2") == 1
            assert calls.count("reviewer_1") == 2
            with pytest.raises(ContinuationError):
                await first.continue_run(result.token, retry=True)
    asyncio.run(check())


def test_decline_and_client_capacity():
    async def invalid(agent, prompt, instructions, reviewer):
        return "invalid" if reviewer else "Answer"
    async def check():
        async with ConfidentAnswers(completion=invalid, continuation_capacity=1) as client:
            first = await client.run(config())
            second = await client.run(config())
            with pytest.raises(ContinuationError):
                await client.continue_run(first.token, retry=False)
            result = await client.continue_run(second.token, retry=False)
            assert not result.needs_confirmation and result.answer is None
    asyncio.run(check())


def test_expired_retry_cannot_be_used(monkeypatch):
    from confident_answers import store
    now = [100.0]
    monkeypatch.setattr(store, "monotonic", lambda: now[0])
    async def invalid(agent, prompt, instructions, reviewer):
        return "invalid" if reviewer else "Answer"
    async def check():
        async with ConfidentAnswers(completion=invalid, continuation_ttl_seconds=10) as client:
            result = await client.run(config())
            now[0] += 11
            with pytest.raises(ContinuationError):
                await client.continue_run(result.token, retry=False)
    asyncio.run(check())


def test_validation_failure_preserves_previous_key_and_real_run_uses_it(monkeypatch):
    requests = []
    def respond(request):
        requests.append(request)
        if request.headers.get("authorization") == "Bearer rejected":
            return httpx.Response(401, json={"error": {"message": "rejected"}})
        assert request.headers["authorization"] == "Bearer accepted"
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        payload = json.loads(request.content)
        text = json.dumps({"candidateId": "solution_1", "rationale": "Best fit"}) if "candidateId" in payload["instructions"] else "Answer"
        return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]})
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    async def check():
        async with ConfidentAnswers() as client:
            models = await client.validate_provider("openai", key="accepted")
            assert models and models[0].provider == "openai"
            with pytest.raises(ProviderError):
                await client.validate_provider("openai", key="rejected")
            body = config().model_dump()
            for agent in body["solutions"] + body["reviewers"]:
                agent.update(provider="openai", model="gpt-4o")
            result = await client.run(body)
            assert result.answer == "Answer"
            assert len([r for r in requests if r.method == "POST"]) == 3
    asyncio.run(check())


def test_builtin_provider_retry_uses_client_store_and_preserves_answers(monkeypatch):
    from confident_answers import providers
    calls = []
    async def complete(http, provider, model, key, prompt, instructions, *, reviewer=False):
        assert key == "artificial-private"
        calls.append(reviewer)
        if reviewer and calls.count(True) == 1:
            return "invalid"
        return '{"candidateId":"solution_1","rationale":"Best fit"}' if reviewer else "Answer"
    monkeypatch.setattr(providers, "complete", complete)
    async def check():
        body = config().model_dump()
        for agent in body["solutions"] + body["reviewers"]:
            agent.update(provider="openai", model="gpt-4o")
        async with ConfidentAnswers(credentials={"openai": "artificial-private"}) as client:
            result = await client.run(body)
            assert result.needs_confirmation
            with pytest.raises(ValueError):
                await client.continue_run(result.token, retry="yes")
            final = await client.continue_run(result.token, retry=True)
            assert final.answer == "Answer"
            assert calls == [False, False, True, True]
            with pytest.raises(ContinuationError):
                await client.continue_run(result.token, retry=True)
    asyncio.run(check())


def test_public_review_reconfiguration_is_client_scoped_and_preserves_answers():
    calls = []
    async def complete(agent, prompt, instructions, reviewer):
        calls.append((agent.model, reviewer))
        if reviewer and agent.model == "test":
            raise ProviderError("Unavailable")
        return '{"candidateId":"solution_1","rationale":"Best fit"}' if reviewer else "Saved answer"
    async def check():
        async with ConfidentAnswers(completion=complete) as first, ConfidentAnswers(completion=complete) as other:
            result = await first.run(config())
            assert result.reviewRecovery
            reviewers = [{"id": "reviewer_1", "provider": "ollama", "model": "replacement"}]
            with pytest.raises(ContinuationError):
                await other.rerun_reviews(result.reviewRecovery.token, reviewers=reviewers)
            final = await first.rerun_reviews(result.reviewRecovery.token, reviewers=reviewers)
            assert final.answer == "Saved answer" and final.reviewRound == 2
            assert final.solutions == result.solutions
            assert calls == [("test", False), ("test", False), ("test", True), ("replacement", True)]
    asyncio.run(check())
