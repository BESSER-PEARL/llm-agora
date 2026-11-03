"""Connection failures are actionable and never expose keys or provider bodies."""
import asyncio
import json
import httpx
import pytest
from fastapi.testclient import TestClient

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


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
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
    discovered = client.post("/api/models", json={"provider": "openai", "key": "artificial-secret"})
    assert discovered.status_code == 400
    expected = "OpenAI (HTTP 429): API quota exhausted; check billing and usage limits."
    assert discovered.json()["detail"] == expected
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
