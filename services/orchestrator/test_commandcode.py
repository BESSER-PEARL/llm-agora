"""Command Code wire contracts; no credentials or paid calls required."""
import asyncio
import json

import httpx
import pytest
from services.orchestrator.testing import SessionClient as TestClient

from services.orchestrator import providers
from services.orchestrator.server import app


CATALOG = {"data": [
    {"id": "deepseek/test", "name": "DeepSeek Test", "supported_endpoints": ["/chat/completions", "/responses"]},
    {"id": "claude-test", "name": "Claude Test", "supported_endpoints": ["/messages"]},
    {"id": "typesafe/jev", "supported_endpoints": ["/systemone"]},
    {"id": "unknown"},
    {"id": "invalid", "supported_endpoints": "/chat/completions"},
]}


@pytest.mark.parametrize("accepted", [True, False])
def test_run_forwards_configured_key_when_public_catalog_accepts_any_key(monkeypatch, accepted):
    generation_calls = []

    def respond(request):
        assert request.headers["authorization"] == "Bearer artificial-saved-key"
        if request.url.path == "/alpha/whoami":
            return httpx.Response(200, json={"success": True, "user": {"id": "test-user"}})
        if request.method == "GET":
            return httpx.Response(200, json=CATALOG)
        generation_calls.append(request)
        assert str(request.url) == "https://api.commandcode.ai/provider/v1/messages"
        if not accepted:
            return httpx.Response(401, json={"error": {"type": "authentication_error", "message": "private artificial-saved-key"}})
        text = "Answer" if len(generation_calls) <= 2 else '{"candidateId":"solution_1","rationale":"Best answer"}'
        return httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    client = TestClient(app)
    assert client.post("/api/models", json={"provider": "commandcode", "key": "artificial-saved-key"}).status_code == 200
    config = {"prompt": "Question", "solutions": [
        {"id": f"solution_{i}", "provider": "commandcode", "model": "claude-test"} for i in (1, 2)],
        "reviewers": [{"id": "reviewer_1", "provider": "commandcode", "model": "claude-test"}]}
    response = client.post("/api/runs", json={"config": config, "credentials": {
        "commandcode": "artificial-saved-key", "openai": "unused-other-provider-key"}})
    assert response.status_code == 200
    assert response.json()["status"] == ("selected" if accepted else "failed")
    assert len(generation_calls) == (3 if accepted else 2)
    assert "artificial-saved-key" not in response.text
    if not accepted:
        assert all("Command Code (HTTP 401): Authentication failed" in item["error"] for item in response.json()["solutions"])


def test_discovery_requires_key_and_filters_non_text_models(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer artificial-key"
        if len(calls) == 1:
            assert str(request.url) == "https://api.commandcode.ai/alpha/whoami"
            assert request.method == "GET"
            return httpx.Response(200, json={"success": True, "user": {"id": "test-user"}})
        assert str(request.url) == "https://api.commandcode.ai/provider/v1/models"
        return httpx.Response(200, json=CATALOG)

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    client = TestClient(app)
    assert any(p["id"] == "commandcode" and p["keyRequired"] for p in client.get("/api/health").json()["providers"])
    assert client.post("/api/models", json={"provider": "commandcode", "key": " "}).status_code == 400
    assert not calls
    response = client.post("/api/models", json={"provider": "commandcode", "key": "artificial-key"})
    assert response.status_code == 200
    assert response.json()["models"] == [
        {"id": "commandcode:claude-test", "provider": "commandcode", "model": "claude-test", "name": "Claude Test"},
        {"id": "commandcode:deepseek/test", "provider": "commandcode", "model": "deepseek/test", "name": "DeepSeek Test"},
    ]
    assert "artificial-key" not in response.text
    assert "test-user" not in response.text
    assert len(calls) == 2


@pytest.mark.parametrize("status,body", [
    (401, {"error": "artificial-private-key"}),
    (403, {}), (429, {}), (503, {}),
    (200, {"success": False}), (200, []),
])
def test_failed_authentication_never_returns_models(monkeypatch, status, body):
    calls = []

    def respond(request):
        calls.append(request)
        assert str(request.url) == "https://api.commandcode.ai/alpha/whoami"
        assert request.headers["authorization"] == "Bearer artificial-private-key"
        return httpx.Response(status, json=body)

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    response = TestClient(app).post("/api/models", json={"provider": "commandcode", "key": "artificial-private-key"})
    assert response.status_code == 400
    assert "models" not in response.json()
    assert "artificial-private-key" not in response.text
    assert len(calls) == 1


@pytest.mark.parametrize("reviewer", [False, True])
@pytest.mark.parametrize("model,route", [("deepseek/test", "/chat/completions"), ("claude-test", "/messages")])
def test_completion_routes_by_advertised_endpoint(model, route, reviewer):
    answer = '{"candidateId":"solution_1","rationale":"Best answer"}' if reviewer else "Answer"
    calls = []

    def respond(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer artificial-key"
        assert request.url.host == "api.commandcode.ai"
        if request.method == "GET":
            return httpx.Response(200, json=CATALOG)
        assert request.url.path == "/provider/v1" + route
        assert request.headers.get("commandcode-session-id")
        payload = json.loads(request.content)
        assert payload["model"] == model
        assert payload["max_tokens"] == (1000 if reviewer else 2400)
        assert payload["messages"][-1] == {"role": "user", "content": "Question"}
        assert "response_format" not in payload and "output_config" not in payload
        if route == "/messages":
            assert payload["system"] == "Instructions"
            return httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": answer}]})
        assert payload["messages"][0] == {"role": "system", "content": "Instructions"}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": answer}}]})

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result = await providers.complete(client, "commandcode", model, "artificial-key", "Question", "Instructions", reviewer=reviewer)
            assert result == answer
        assert len(calls) == 2
        assert providers.review_format("commandcode", model) == "prompt_json"

    asyncio.run(check())


@pytest.mark.parametrize("model", ["typesafe/jev", "unknown", "missing"])
def test_unsupported_models_never_receive_generation_requests(model):
    def respond(request):
        assert request.method == "GET"
        return httpx.Response(200, json=CATALOG)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with pytest.raises(providers.ProviderError, match="no supported text endpoint"):
                await providers.complete(client, "commandcode", model, "artificial-key", "Question", "Instructions")

    asyncio.run(check())


@pytest.mark.parametrize("model,body,error", [
    ("deepseek/test", {"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]}, "incomplete"),
    ("deepseek/test", {"choices": [{"finish_reason": "stop", "message": {"refusal": "private"}}]}, "refused"),
    ("claude-test", {"stop_reason": "max_tokens", "content": []}, "output limit"),
    ("claude-test", {"stop_reason": "refusal", "content": []}, "refused"),
])
def test_incomplete_and_refused_answers_are_not_used(model, body, error):
    def respond(request):
        return httpx.Response(200, json=CATALOG if request.method == "GET" else body)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with pytest.raises(providers.ProviderError, match=f"Command Code.*{error}"):
                await providers.complete(client, "commandcode", model, "artificial-key", "Question", "Instructions")

    asyncio.run(check())
