"""Hosted BYOK admission and two-browser authorization tests; no real providers."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from confident_answers import store
from services.orchestrator import providers, security, server
from services.orchestrator.demo import SCENARIOS
from services.orchestrator.security import Settings

ORIGIN = "https://governed.example"
SENTINEL = "artificial-secret-DO-NOT-LOG"
continuations = server.app.state.security.continuations


@pytest.fixture(autouse=True)
def hosted_and_no_network(monkeypatch):
    server.app.state.security.settings = Settings(hosted=True, origin=ORIGIN, allow_local_providers=False)
    original_send = httpx.AsyncClient.send
    async def guarded_send(client, *args, **kwargs):
        assert isinstance(client._transport, (httpx.ASGITransport, httpx.MockTransport)), "External HTTP forbidden"
        return await original_send(client, *args, **kwargs)
    monkeypatch.setattr(httpx.AsyncClient, "send", guarded_send)


def browser(address="203.0.113.10"):
    client = TestClient(server.app, base_url=ORIGIN, client=(address, 50000), headers={"Origin": ORIGIN})
    response = client.get("/api/session")
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return client


def demo_payload(scenario="leader-missing"):
    return {"scenarioId": scenario, "config": deepcopy(SCENARIOS[scenario]["config"])}


def live_payload():
    config = deepcopy(SCENARIOS["plurality"]["config"])
    config["solutions"] = [
        {"id": "solution_1", "provider": "openai", "model": "gpt-6-sol"},
        {"id": "solution_2", "provider": "anthropic", "model": "claude-sonnet-5-5"}]
    config["reviewers"] = [
        {"id": "reviewer_1", "provider": "openai", "model": "gpt-6-astra"},
        {"id": "reviewer_2", "provider": "anthropic", "model": "claude-opus-5-5"}]
    return {"config": config, "credentials": {"openai": SENTINEL, "anthropic": "artificial-anthropic"}}


def assert_safe(response, status):
    assert response.status_code == status, response.text
    assert SENTINEL not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "script-src 'self'" in response.headers["content-security-policy"]


def test_cookie_identity_csrf_and_unknown_cookie_are_server_owned():
    a, b = browser(), browser()
    assert a.cookies != b.cookies
    assert a.headers["X-CSRF-Token"] != b.headers["X-CSRF-Token"]
    cookie = a.get("/api/session").headers.get("set-cookie")
    assert cookie is None  # Never renew the absolute expiry.
    fresh = TestClient(server.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    response = fresh.get("/api/session")
    header = response.headers["set-cookie"]
    assert header.startswith("__Host-governed-session=")
    assert "HttpOnly" in header and "Secure" in header and "SameSite=strict" in header and "Path=/" in header
    assert "Domain=" not in header and "Max-Age=" not in header
    fresh.cookies.set("__Host-governed-session", "attacker-chosen", domain="governed.example", path="/")
    assert_safe(fresh.get("/api/session"), 401)
    assert all("attacker-chosen" not in item for item in server.app.state.security.sessions)


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": ""},
    {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
    {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": ""},
])
def test_write_origin_fetch_metadata_and_csrf_are_required(headers):
    client = browser()
    assert_safe(client.post("/api/demo/runs", json=demo_payload(), headers=headers), 403)
    assert not continuations._items


def test_bootstrap_requires_same_origin_and_writes_require_live_session():
    client = TestClient(server.app, base_url=ORIGIN)
    assert_safe(client.get("/api/session"), 403)
    assert_safe(client.get("/api/session", headers={"Sec-Fetch-Site": "cross-site"}), 403)
    assert client.get("/api/session", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    client.cookies.clear()
    assert_safe(client.post("/api/runs", json=live_payload(), headers={"Origin": ORIGIN}), 401)


def test_two_sessions_cannot_read_retry_or_consume_each_others_demo_continuation():
    a, b = browser(), browser("203.0.113.11")
    initial = a.post("/api/demo/runs", json=demo_payload()).json()
    token = initial["continuation"]["token"]
    path = f"/api/demo/runs/{token}/continue"
    for retry in (True, False):
        assert_safe(b.post(path, json={"retry": retry}), 410)
    assert token in continuations._items
    result = a.post(path, json={"retry": True})
    assert_safe(result, 200)
    assert result.json()["winner"]["id"] == "solution_2"
    assert_safe(a.post(path, json={"retry": True}), 410)


def test_live_selective_retry_stays_owned_and_keeps_keys_out_of_state(monkeypatch):
    calls = []
    async def complete(client, provider, model, key, prompt, instructions, *, reviewer=False):
        assert key == {"openai": SENTINEL, "anthropic": "artificial-anthropic"}[provider]
        recovery = "previous attempt" in instructions
        calls.append((provider, reviewer, recovery))
        if not reviewer:
            return "Artificial answer"
        return "invalid" if provider == "openai" and not recovery else json.dumps({"candidateId": "solution_2", "rationale": "Artificial choice"})
    monkeypatch.setattr(providers, "complete", complete)
    a, b = browser(), browser("203.0.113.11")
    initial = a.post("/api/runs", json=live_payload())
    assert_safe(initial, 200)
    token = initial.json()["continuation"]["token"]
    path = f"/api/runs/{token}/continue"
    assert SENTINEL not in repr(continuations._items)
    assert_safe(b.post(path, json={"retry": True, "credentials": {"openai": SENTINEL}}), 410)
    assert len(calls) == 4
    assert_safe(a.post(path, json={"retry": True}), 400)
    result = a.post(path, json={"retry": True, "credentials": {"openai": SENTINEL}})
    assert_safe(result, 200)
    assert result.json()["winner"]["id"] == "solution_2"
    assert calls[4:] == [("openai", True, True)]


def test_hosted_review_recovery_keeps_partial_decision_and_reuses_answers(monkeypatch):
    calls = []

    async def list_models(provider, key):
        assert (provider, key) == ("commandcode", SENTINEL)
        return [{"id": "commandcode:replacement", "provider": provider, "model": "replacement", "name": "Replacement"}]

    async def complete(client, provider, model, key, prompt, instructions, *, reviewer=False):
        calls.append((provider, reviewer))
        if not reviewer:
            return f"Saved answer from {model}"
        if provider == "openai":
            raise providers.ProviderError("Reviewer unavailable")
        if provider == "commandcode":
            assert key == SENTINEL
        return '{"candidateId":"solution_2","rationale":"Best fit"}'

    monkeypatch.setattr(server, "list_models", list_models)
    monkeypatch.setattr(providers, "complete", complete)
    a, b = browser(), browser("203.0.113.11")
    connection = a.post("/api/models", json={"provider": "commandcode", "key": SENTINEL})
    assert_safe(connection, 200)
    model = connection.json()["models"][0]["model"]
    first = a.post("/api/runs", json=live_payload())
    assert_safe(first, 200)
    initial = first.json()
    assert initial["status"] == "incomplete" and initial["winner"] is None
    assert initial["partialDecision"]["winner"]["id"] == "solution_2"

    path = f"/api/runs/{initial['reviewRecovery']['token']}/reviews"
    reviewer = {"id": "reviewer_1", "provider": "commandcode", "model": model}
    replacement = {"reviewers": [reviewer], "credentials": {"commandcode": SENTINEL}}
    assert_safe(b.post(path, json=replacement), 410)
    assert_safe(a.post(path, json={"reviewers": [{**reviewer, "provider": "ollama"}]}), 403)
    assert len(calls) == 4

    recovered = a.post(path, json=replacement)
    assert_safe(recovered, 200)
    result = recovered.json()
    assert result["solutions"] == initial["solutions"]
    assert result["status"] == "selected" and result["reviewRound"] == 2
    assert result["winner"]["id"] == "solution_2"
    assert calls[4:] == [("commandcode", True)]
    assert_safe(a.post(path, json=replacement), 410)


def test_pending_capacity_never_evicts_another_owner(monkeypatch):
    monkeypatch.setattr(continuations, "capacity", 2)
    monkeypatch.setattr(continuations, "owner_capacity", 1)
    a, b, c = browser(), browser("203.0.113.11"), browser("203.0.113.12")
    first = a.post("/api/demo/runs", json=demo_payload()).json()["continuation"]["token"]
    other = b.post("/api/demo/runs", json=demo_payload()).json()["continuation"]["token"]
    assert_safe(c.post("/api/demo/runs", json=demo_payload()), 503)
    replacement = a.post("/api/demo/runs", json=demo_payload()).json()["continuation"]["token"]
    assert set(continuations._items) == {other, replacement}
    assert first not in continuations._items
    assert b.post(f"/api/demo/runs/{other}/continue", json={"retry": True}).status_code == 200


def test_cleanup_purges_expired_continuations_without_another_run(monkeypatch):
    client = browser()
    client.post("/api/demo/runs", json=demo_payload())
    assert continuations._items
    now = store.monotonic()
    monkeypatch.setattr(store, "monotonic", lambda: now + continuations.ttl_seconds + 1)
    server.app.state.security.cleanup()
    assert not continuations._items


@pytest.mark.parametrize("expire", [False, True])
def test_ended_or_expired_sessions_cannot_continue_and_release_pending_data(monkeypatch, expire):
    client = browser()
    token = client.post("/api/demo/runs", json=demo_payload()).json()["continuation"]["token"]
    if expire:
        now = security.monotonic()
        monkeypatch.setattr(security, "monotonic", lambda: now + 3601)
    else:
        assert client.delete("/api/session").status_code == 204
    assert_safe(client.post(f"/api/demo/runs/{token}/continue", json={"retry": True}), 401)
    assert not continuations._items
    replacement = browser()
    assert_safe(replacement.post(f"/api/demo/runs/{token}/continue", json={"retry": False}), 410)


@pytest.mark.parametrize("provider", ["ollama", "litellm"])
def test_host_local_discovery_and_execution_rejected_before_http(provider):
    client = browser()
    assert provider not in {item["id"] for item in client.get("/api/health").json()["providers"]}
    assert_safe(client.post("/api/models", json={"provider": provider, "key": SENTINEL}), 403)
    payload = live_payload()
    payload["config"]["solutions"][0]["provider"] = provider
    assert_safe(client.post("/api/runs", json=payload), 403)
    # Offline fixtures may name these providers; they perform no HTTP.
    assert client.post("/api/demo/runs", json=demo_payload("plurality")).status_code == 200


def test_explicit_local_provider_opt_in(monkeypatch):
    state = server.app.state.security
    state.settings = replace(state.settings, allow_local_providers=True)
    async def models(provider, key):
        assert provider == "ollama" and key == SENTINEL
        return []
    monkeypatch.setattr(server, "list_models", models)
    assert browser().post("/api/models", json={"provider": "ollama", "key": SENTINEL}).status_code == 200


def test_body_size_json_encoding_and_sanitized_validation():
    client = browser()
    assert_safe(client.post("/api/runs", content=SENTINEL * 6000, headers={"Content-Type": "application/json"}), 413)
    assert_safe(client.post("/api/runs", content="{}", headers={"Content-Type": "text/plain"}), 415)
    assert_safe(client.post("/api/runs", json={}, headers={"Content-Encoding": "gzip"}), 415)
    assert_safe(client.post("/api/runs", json={SENTINEL: SENTINEL}), 422)
    assert_safe(client.post("/api/runs", content='{"credentials":"' + SENTINEL, headers={"Content-Type": "application/json"}), 422)


def test_chunked_body_cap_and_upload_deadline():
    state = server.app.state.security
    state.settings = replace(state.settings, max_body=1024, body_timeout=0.02)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            csrf = (await client.get("/api/session")).json()["csrfToken"]
            async def chunks():
                yield b"x" * 800
                yield b"x" * 800
            async def slow():
                await asyncio.sleep(0.05)
                yield b"{}"
            headers = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
            assert_safe(await client.post("/api/runs", content=chunks(), headers=headers), 413)
            assert_safe(await client.post("/api/runs", content=slow(), headers=headers), 408)
            assert not state.active
    asyncio.run(check())


@pytest.mark.parametrize("limit", ["ip_rate", "global_rate", "session_rate"])
def test_enforced_rate_limits_and_retry_after(limit):
    client = browser()
    state = server.app.state.security
    state.rates.clear()
    state.settings = replace(state.settings, **{limit: 1})
    if limit == "session_rate":
        first = client.post("/api/runs", json={})
        second = client.post("/api/runs", json={})
        assert first.status_code == 422
    else:
        assert client.get("/api/health").status_code == 200
        second = client.get("/api/health", headers={"X-Forwarded-For": "attacker-changed"})
    assert_safe(second, 429)
    assert int(second.headers["retry-after"]) > 0


def test_session_minting_and_registry_are_bounded():
    state = server.app.state.security
    state.settings = replace(state.settings, session_creation_rate=1)
    browser()
    client = TestClient(server.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=("203.0.113.10", 50001))
    assert_safe(client.get("/api/session"), 429)
    state.settings = replace(state.settings, max_sessions=1)
    assert_safe(client.get("/api/session", headers={"X-Forwarded-For": "203.0.113.11"}), 429)
    other = TestClient(server.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=("203.0.113.11", 50000))
    assert_safe(other.get("/api/session"), 503)


@pytest.mark.parametrize("limit", ["session_concurrency", "ip_concurrency", "global_concurrency"])
def test_concurrent_runs_rejected_and_slots_released(monkeypatch, limit):
    state = server.app.state.security
    state.settings = replace(state.settings, **{limit: 1})
    a = browser()
    b = a if limit == "session_concurrency" else browser("203.0.113.11" if limit == "global_concurrency" else "203.0.113.10")
    started, release = Event(), Event()
    async def waiting(request, **kwargs):
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        return {"completed": True}
    monkeypatch.setattr(server, "execute_run", waiting)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(a.post, "/api/runs", json=live_payload())
        try:
            assert started.wait(5)
            assert_safe(b.post("/api/runs", json=live_payload()), 429)
        finally:
            release.set()
        assert pending.result(5).status_code == 200
    assert not state.active
    assert b.post("/api/runs", json=live_payload()).status_code == 200


def test_total_deadline_cancels_work_and_releases_capacity(monkeypatch):
    state = server.app.state.security
    state.settings = replace(state.settings, request_timeout=0.02)
    cancelled = []
    async def slow(request, **kwargs):
        try:
            await asyncio.sleep(1)
        finally:
            cancelled.append(True)
    monkeypatch.setattr(server, "execute_run", slow)
    assert_safe(browser().post("/api/runs", json=live_payload()), 504)
    assert cancelled == [True] and not state.active


def test_unexpected_errors_and_logs_do_not_echo_secrets(monkeypatch, caplog):
    async def explode(request, **kwargs):
        raise RuntimeError(SENTINEL)
    monkeypatch.setattr(server, "execute_run", explode)
    assert_safe(browser().post("/api/runs", json=live_payload()), 500)
    assert SENTINEL not in caplog.text
    assert "Unhandled application failure" in caplog.text
    assert not server.app.state.security.active


def test_unexpected_provider_failure_cancels_peers_before_releasing_admission(monkeypatch):
    cancelled = []
    async def complete(client, provider, model, key, prompt, instructions, *, reviewer=False):
        if provider == "openai":
            await asyncio.sleep(0.01)
            raise RuntimeError(SENTINEL)
        try:
            await asyncio.sleep(1)
        finally:
            cancelled.append(provider)
    monkeypatch.setattr(providers, "complete", complete)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            csrf = (await client.get("/api/session")).json()["csrfToken"]
            response = await client.post("/api/runs", json=live_payload(), headers={"X-CSRF-Token": csrf})
            assert_safe(response, 500)
            # This assertion runs before the test loop shuts down: leftover
            # gather tasks would still be running with credentials here.
            assert cancelled == ["anthropic"]
            assert not server.app.state.security.active
    asyncio.run(check())


def test_host_https_headers_and_private_paths():
    client = browser()
    for path in ("/", "/api/health", "/.claude/hosted-byok-security-2026-11-03.md", "/.env", "/services/orchestrator/server.py", "/docs", "/api/missing"):
        response = client.get(path)
        assert response.headers["strict-transport-security"] == "max-age=31536000"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "'unsafe-inline'" not in response.headers["content-security-policy"]
        if path not in {"/", "/api/health"}:
            assert response.status_code == 404
    assert_safe(client.get("/api/health", headers={"Host": "evil.example"}), 400)
    plain = TestClient(server.app, base_url="http://governed.example", headers={"Origin": ORIGIN})
    assert_safe(plain.get("/api/health", headers={"X-Forwarded-Proto": "https"}), 400)


def test_development_guard_rejects_remote_callers_and_preserves_loopback():
    server.app.state.security.settings = Settings()
    local = TestClient(server.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert local.get("/api/health").status_code == 200
    remote = TestClient(server.app, base_url="http://127.0.0.1:8000", client=("203.0.113.10", 50000))
    assert_safe(remote.get("/api/health"), 403)


@pytest.mark.parametrize("origin", ["", "http://site.example", "https://site.example/path", "https://user:pass@site.example", "https://site.example?x=1"])
def test_hosted_startup_rejects_unsafe_origin(monkeypatch, origin):
    monkeypatch.setenv("APP_MODE", "hosted")
    monkeypatch.setenv("APP_ORIGIN", origin)
    with pytest.raises(ValueError):
        Settings.from_env()
