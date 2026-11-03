"""Authenticated test browser for the pre-existing engine regression suite."""
from fastapi.testclient import TestClient as BaseClient


class SessionClient(BaseClient):
    def __init__(self, app):
        super().__init__(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000),
                         headers={"Origin": "http://127.0.0.1:8000"})

    def request(self, method, url, **kwargs):
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            session = super().request("GET", "/api/session")
            if session.status_code == 401:
                session = super().request("GET", "/api/session")
            assert session.status_code == 200, session.text
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "X-CSRF-Token": session.json()["csrfToken"]}
        return super().request(method, url, **kwargs)
