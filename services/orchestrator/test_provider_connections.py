"""Connection failures are actionable and never expose keys or provider bodies."""
import asyncio
import json
import httpx
import pytest
from services.orchestrator.testing import SessionClient as TestClient

from services.orchestrator import providers
from services.orchestrator.server import app


def request_error(provider, response=None, failure=None):
    def respond(request):
        if failure:
            raise failure("private provider body with artificial-secret", request=request)
        return response

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with pytest.raises(providers.ProviderError) as error:
                await providers._request(client, provider, "/v1/models", "artificial-secret")
        message = str(error.value)
        assert providers.PROVIDERS[provider]["name"] in message
        assert "artificial-secret" not in message
        assert "private provider body" not in message
        return message

    return asyncio.run(check())


@pytest.mark.parametrize("provider", ["openai", "anthropic", "commandcode"])
@pytest.mark.parametrize("status", [401, 403, 503])
def test_connection_http_errors_are_sanitized(provider, status):
    message = request_error(provider, httpx.Response(status, json={"error": "private provider body with artificial-secret"}))
    assert f"HTTP {status}" in message
    assert {401: "Authentication failed", 403: "Access denied", 503: "Provider service error"}[status] in message


@pytest.mark.parametrize("status,error,expected", [
    (429, {"code": "credit_balance_exhausted", "type": "insufficient_quota"}, "API credits exhausted"),
    (429, {"code": "organization_spend_limit_exceeded", "type": "insufficient_quota"}, "Organization spending limit reached"),
    (429, {"code": "project_spend_limit_exceeded", "type": "insufficient_quota"}, "Project spending limit reached"),
    (429, {"code": "organization_usage_limit_exceeded", "type": "insufficient_quota"}, "Organization usage limit reached"),
    (429, {"code": "insufficient_quota"}, "API quota exhausted"),
    (402, {"type": "billing_error"}, "Billing or payment problem"),
    (402, {}, "Billing or payment problem"),
    (429, {"code": None, "type": "insufficient_quota"}, "API quota exhausted"),
    (429, {"code": "rate_limit_exceeded"}, "Rate limit reached"),
    (429, {"type": "rate_limit_error"}, "Rate limit reached"),
    (429, {"code": "slow_down"}, "Requests are arriving too quickly"),
    (429, {}, "Request limit reached; check rate limits and billing"),
    (404, {"code": "model_not_found"}, "Selected model is unavailable or inaccessible"),
    (403, {"code": "model_not_found"}, "Selected model is unavailable or inaccessible"),
    (400, {"code": "unsupported_model"}, "Selected model is incompatible with this app"),
    (400, {"code": "model_not_supported"}, "Selected model is incompatible with this app"),
    (400, {"code": "context_length_exceeded"}, "Model input limit exceeded"),
    (400, {"code": "unsupported_parameter"}, "A request setting is unsupported"),
    (400, {"message": "The model is not supported with the Responses API. artificial-secret"}, "Selected model is incompatible with this app"),
    (400, {"message": "This model does not support the Responses API. artificial-secret"}, "Selected model is incompatible with this app"),
    (400, {"message": "Model is not supported in the v1/responses endpoint. artificial-secret"}, "Selected model is incompatible with this app"),
    (400, {"code": "unknown-code-artificial-secret", "type": "unknown-type-artificial-secret"}, "Request rejected"),
    (404, {}, "Requested model or endpoint was not found"),
    (413, {}, "Request too large"),
    (422, {}, "Request rejected"),
    (504, {}, "Provider timed out"),
    (418, {}, "Request failed"),
])
def test_provider_error_diagnostics(status, error, expected):
    error = {"message": "private provider body with artificial-secret", **error}
    message = request_error("openai", httpx.Response(status, json={"error": error}))
    assert expected in message
    assert f"HTTP {status}" in message
    assert len(message) < 200


@pytest.mark.parametrize("body", [None, [], "private provider body with artificial-secret",
    {"error": None}, {"error": []}, {"error": {"code": {}, "type": [], "message": 42}}])
def test_malformed_error_bodies_keep_status_without_echoing_them(body):
    message = request_error("openai", httpx.Response(429, content=json.dumps(body)))
    assert message == "OpenAI (HTTP 429): Request limit reached; check rate limits and billing."


def test_non_json_provider_error_keeps_http_status():
    message = request_error("openai", httpx.Response(502, text="<html>private provider body with artificial-secret</html>"))
    assert message == "OpenAI (HTTP 502): Provider service error; try again later."


@pytest.mark.parametrize("failure,expected", [
    (httpx.ReadTimeout, "Request timed out"),
    (httpx.ConnectError, "Connection failed"),
])
def test_network_failures_do_not_guess_billing_or_model_status(failure, expected):
    message = request_error("openai", failure=failure)
    assert expected in message
    assert "HTTP" not in message and "billing" not in message


def test_invalid_success_response_is_distinct_from_connection_failure():
    message = request_error("openai", httpx.Response(200, text="not JSON artificial-secret"))
    assert message == "OpenAI: Provider returned an invalid response; try again later."


def test_discovery_and_failed_agent_outputs_expose_only_safe_diagnostics(monkeypatch):
    def reject(request):
        return httpx.Response(429, json={"error": {"code": "insufficient_quota", "message": "private provider body with artificial-secret"}})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(**kwargs, transport=httpx.MockTransport(reject)))
    client = TestClient(app)
    discovered = client.post("/api/models", json={"provider": "litellm", "key": "artificial-secret"})
    assert discovered.status_code == 400
    expected = "OpenAI (HTTP 429): API quota exhausted; check billing and usage limits."
    assert discovered.json()["detail"] == expected.replace("OpenAI", "LiteLLM")
    configured = {"prompt": "Artificial question", "solutions": [
        {"id": f"solution_{i}", "provider": "openai", "model": "gpt-4"} for i in (1, 2)],
        "reviewers": [{"id": "reviewer_1", "provider": "openai", "model": "gpt-4"}]}
    response = client.post("/api/runs", json={"config": configured, "credentials": {"openai": "artificial-secret"}})
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "failed" and result["winner"] is None
    assert all(item["error"] == expected for item in result["solutions"])
    assert result["reviews"] == []
    assert "artificial-secret" not in response.text and "private provider body" not in response.text


@pytest.mark.parametrize("provider,catalog,count", [
    ("openai", providers.OPENAI_CATALOG, 10), ("anthropic", providers.ANTHROPIC_CATALOG, 12)])
def test_catalog_endpoint_validates_key_before_returning_catalog(monkeypatch, provider, catalog, count):
    calls = []
    def respond(request):
        calls.append(request)
        assert request.method == "GET"
        assert str(request.url) == providers.PROVIDERS[provider]["url"] + "/v1/models"
        if provider == "anthropic":
            assert request.headers["x-api-key"] == "artificial-unverified-key"
            assert request.headers["anthropic-version"] == "2026-10-21"
            assert "authorization" not in request.headers
        else:
            assert request.headers["authorization"] == "Bearer artificial-unverified-key"
        return httpx.Response(200, json={"data": []})
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    client = TestClient(app)
    response = client.post("/api/models", json={"provider": provider, "key": "artificial-unverified-key"})
    assert response.status_code == 200
    models = response.json()["models"]
    assert [model["model"] for model in models] == [model["id"] for model in catalog["models"]]
    assert len(models) == count
    assert "artificial-unverified-key" not in response.text
    assert client.post("/api/models", json={"provider": provider, "key": "  "}).status_code == 400
    assert len(calls) == 1


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize("status,body", [(401, {"error": "artificial-private"}), (403, {}), (429, {}), (503, {}), (200, {}), (200, {"data": "invalid"})])
def test_cloud_setup_rejects_failed_validation_without_returning_catalog(monkeypatch, provider, status, body):
    def respond(request):
        assert request.method == "GET"
        return httpx.Response(status, json=body)
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    response = TestClient(app).post("/api/models", json={"provider": provider, "key": "artificial-private"})
    assert response.status_code == 400
    assert "models" not in response.json()
    assert "artificial-private" not in response.text


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_cloud_setup_rejects_unreachable_validation_endpoint(monkeypatch, provider):
    def respond(request):
        raise httpx.ReadTimeout("artificial-private", request=request)
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    response = TestClient(app).post("/api/models", json={"provider": provider, "key": "artificial-private"})
    assert response.status_code == 400
    assert "Request timed out" in response.json()["detail"]
    assert "artificial-private" not in response.text


@pytest.mark.parametrize("path,body,status", [
    ("/api/health", None, 200),
    ("/api/models", {"provider": "anthropic", "key": "artificial-private"}, 200),
    ("/api/models", {"provider": "anthropic", "key": " "}, 400),
    ("/api/runs", {"credentials": {"anthropic": "artificial-private"}}, 422),
    ("/api/runs/invalid-token/continue", {"retry": False}, 410),
])
def test_api_success_and_error_responses_are_not_cacheable(monkeypatch, path, body, status):
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(**kwargs,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"data": []}))))
    client = TestClient(app)
    response = client.get(path) if body is None else client.post(path, json=body)
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert "artificial-private" not in response.text
