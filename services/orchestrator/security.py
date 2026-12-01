"""Single-process anonymous sessions and bounded HTTP admission controls.

This is browser isolation, not proof of a person's identity or a bot defense.
Use one worker/replica; the trusted ingress must supply additional limits.
"""
import asyncio
from collections import Counter
from dataclasses import dataclass
import hashlib
from ipaddress import ip_address
import logging
import os
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from confident_answers.store import ContinuationStore


CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "img-src 'self'; font-src 'self'; connect-src 'self'; "
       "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'")


def _positive(name, default):
    value = int(os.getenv(name, default))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


@dataclass(frozen=True)
class Settings:
    hosted: bool = False
    origin: str = ""
    allow_local_providers: bool = True
    session_ttl: int = 3600
    max_sessions: int = 2048
    max_body: int = 131072
    body_timeout: float = 10
    request_timeout: float = 240
    ip_rate: int = 120
    session_rate: int = 12
    global_rate: int = 600
    session_creation_rate: int = 10
    global_concurrency: int = 4
    ip_concurrency: int = 2
    session_concurrency: int = 1
    max_rate_buckets: int = 8192

    @classmethod
    def from_env(cls):
        mode = os.getenv("APP_MODE", "development")
        if mode not in {"development", "hosted"}:
            raise ValueError("APP_MODE must be development or hosted")
        hosted = mode == "hosted"
        origin = os.getenv("APP_ORIGIN", "").rstrip("/")
        parsed = urlsplit(origin)
        if hosted and (parsed.scheme != "https" or not parsed.hostname or parsed.username or
                       parsed.password or parsed.path or parsed.query or parsed.fragment):
            raise ValueError("Hosted mode requires APP_ORIGIN as an HTTPS origin without a path")
        local = os.getenv("ALLOW_LOCAL_PROVIDERS", "0" if hosted else "1")
        if local not in {"0", "1"}:
            raise ValueError("ALLOW_LOCAL_PROVIDERS must be 0 or 1")
        return cls(hosted=hosted, origin=origin, allow_local_providers=local == "1",
            **{field: _positive(env, default) for field, env, default in (
                ("session_ttl", "SESSION_TTL_SECONDS", 3600),
                ("max_sessions", "MAX_SESSIONS", 2048),
                ("max_body", "MAX_REQUEST_BYTES", 131072),
                ("body_timeout", "BODY_TIMEOUT_SECONDS", 10),
                ("request_timeout", "REQUEST_TIMEOUT_SECONDS", 240),
                ("ip_rate", "IP_REQUESTS_PER_MINUTE", 120),
                ("session_rate", "SESSION_WRITES_PER_MINUTE", 12),
                ("global_rate", "GLOBAL_REQUESTS_PER_MINUTE", 600),
                ("session_creation_rate", "IP_SESSIONS_PER_MINUTE", 10),
                ("global_concurrency", "GLOBAL_CONCURRENT_RUNS", 4),
                ("ip_concurrency", "IP_CONCURRENT_RUNS", 2),
                ("session_concurrency", "SESSION_CONCURRENT_RUNS", 1),
                ("max_rate_buckets", "MAX_RATE_BUCKETS", 8192))})

    @property
    def cookie_name(self):
        return "__Host-governed-session" if self.hosted else "governed-session-dev"


@dataclass
class Session:
    expires: float
    csrf: str


class Rejected(Exception):
    def __init__(self, status, detail, retry=None):
        self.status, self.detail, self.retry = status, detail, retry


class SessionContinuations:
    def __init__(self, store, owner):
        self.store = store
        self.owner = owner

    def save(self, state):
        return self.store.save(state, owner=self.owner)

    def load(self, token, mode, *, consume):
        return self.store.load(token, mode, consume=consume, owner=self.owner)


class SecurityState:
    def __init__(self, settings):
        self.settings = settings
        self.lock = Lock()
        self.sessions = {}
        self.rates = {}
        self.active = Counter()
        self.continuations = ContinuationStore(owner_capacity=4)

    def _prune(self, now):
        # Purge prompts/answers belonging to expired sessions too.
        for owner, session in list(self.sessions.items()):
            if session.expires <= now:
                del self.sessions[owner]
                self.continuations.discard_owner(owner)
        for key, (until, _) in list(self.rates.items()):
            if until <= now:
                del self.rates[key]

    def rate(self, key, limit):
        # Fixed 60-second windows, bounded storage, no eviction of live buckets.
        now = monotonic()
        with self.lock:
            self._prune(now)
            until, used = self.rates.get(key, (now + 60, 0))
            if used >= limit:
                raise Rejected(429, "Request limit reached. Wait before trying again.", max(1, int(until - now) + 1))
            if key not in self.rates and len(self.rates) >= self.settings.max_rate_buckets:
                raise Rejected(503, "The service is busy. Try again later.", 60)
            self.rates[key] = (until, used + 1)

    def lookup(self, cookie):
        if not cookie or len(cookie) > 100:
            return None
        owner = hashlib.sha256(cookie.encode()).hexdigest()
        with self.lock:
            self._prune(monotonic())
            return (owner, self.sessions[owner]) if owner in self.sessions else None

    def cleanup(self):
        with self.lock:
            self._prune(monotonic())
        self.continuations.prune()

    def create(self, address):
        self.rate(("create", address), self.settings.session_creation_rate)
        with self.lock:
            self._prune(monotonic())
            if len(self.sessions) >= self.settings.max_sessions:
                raise Rejected(503, "The service is busy. Try again later.", 60)
            cookie, csrf = token_urlsafe(32), token_urlsafe(32)
            owner = hashlib.sha256(cookie.encode()).hexdigest()
            self.sessions[owner] = Session(monotonic() + self.settings.session_ttl, csrf)
            return cookie, csrf

    def revoke(self, owner):
        with self.lock:
            self.sessions.pop(owner, None)
            self.continuations.discard_owner(owner)

    def acquire(self, owner, address):
        keys = (("global", "all"), ("ip", address), ("session", owner))
        limits = (self.settings.global_concurrency, self.settings.ip_concurrency, self.settings.session_concurrency)
        with self.lock:
            if any(self.active[key] >= limit for key, limit in zip(keys, limits)):
                raise Rejected(429, "Another run is in progress or the service is busy. Wait before trying again.", 5)
            self.active.update(keys)
        return keys

    def release(self, keys):
        with self.lock:
            for key in keys:
                self.active[key] -= 1
                if not self.active[key]:
                    del self.active[key]


def loopback(host):
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


class SecurityMiddleware:
    """Pure ASGI: bound raw bodies before FastAPI parses credential-bearing JSON."""
    def __init__(self, app, state):
        self.app, self.state = app, state

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        settings = self.state.settings
        headers = Headers(scope=scope)
        api = scope["path"].startswith("/api/")
        started = False
        keys = None
        owner = None

        async def secured_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                response_headers = MutableHeaders(scope=message)
                response_headers["Content-Security-Policy"] = CSP
                response_headers["X-Content-Type-Options"] = "nosniff"
                response_headers["X-Frame-Options"] = "DENY"
                response_headers["Referrer-Policy"] = "no-referrer"
                response_headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
                response_headers["Cross-Origin-Opener-Policy"] = "same-origin"
                if settings.hosted:
                    response_headers["Strict-Transport-Security"] = "max-age=31536000"
                if api or "text/html" in response_headers.get("content-type", ""):
                    response_headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            address = (scope.get("client") or ("unknown", 0))[0]
            authority = urlsplit("//" + headers.get("host", ""))
            if settings.hosted:
                if headers.get("host", "").lower() != urlsplit(settings.origin).netloc.lower():
                    raise Rejected(400, "Unrecognized host.")
                if scope.get("scheme") != "https":
                    # Reject instead of redirecting a credential-bearing HTTP POST.
                    raise Rejected(400, "HTTPS is required.")
            elif not loopback(authority.hostname or "") or not loopback(address):
                raise Rejected(403, "Development mode accepts loopback requests only. Configure hosted mode for public access.")

            if api:
                self.state.rate(("global", "all"), settings.global_rate)
                self.state.rate(("ip", address), settings.ip_rate)
                unsafe = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
                if unsafe or scope["path"] == "/api/session":
                    origin = headers.get("origin")
                    if settings.hosted:
                        allowed = origin == settings.origin
                    else:
                        parsed = urlsplit(origin or "")
                        allowed = (parsed.scheme == "http" and loopback(parsed.hostname or "") and
                                   not parsed.username and not parsed.password and not parsed.path and
                                   not parsed.query and not parsed.fragment)
                    # Same-origin GET bootstrap has no Origin in browsers. Require
                    # Fetch Metadata then; non-browser callers can send Origin.
                    if not allowed and not (not unsafe and origin is None and headers.get("sec-fetch-site") == "same-origin"):
                        raise Rejected(403, "Use this website from its configured origin.")
                    if headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
                        raise Rejected(403, "Cross-origin requests are not allowed.")
                request = Request(scope)
                saved = self.state.lookup(request.cookies.get(settings.cookie_name))
                if unsafe:
                    if saved is None:
                        raise Rejected(401, "Your session expired or ended. Refresh the page and reconnect providers.")
                    owner, session = saved
                    if not compare_digest(headers.get("x-csrf-token", "").encode(), session.csrf.encode()):
                        raise Rejected(403, "Session verification failed. Refresh the page and try again.")
                    state = scope.setdefault("state", {})
                    state["session_id"] = owner
                    state["continuation_store"] = SessionContinuations(self.state.continuations, owner)
                    self.state.rate(("session", owner), settings.session_rate)
                    if scope["path"] != "/api/session":
                        keys = self.state.acquire(owner, address)
                    if scope["method"] == "POST" and headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
                        raise Rejected(415, "Send JSON requests using application/json.")
                    if headers.get("content-encoding", "identity") != "identity":
                        raise Rejected(415, "Compressed request bodies are not supported.")
                    length = headers.get("content-length")
                    if length is not None and (len(length) > 20 or not length.isascii() or not length.isdecimal()):
                        raise Rejected(400, "Invalid request length.")
                    if length is not None and int(length) > settings.max_body:
                        raise Rejected(413, "Request too large. Shorten the prompt or use fewer agents.")
                    body = bytearray()
                    async def read_body():
                        while True:
                            message = await receive()
                            if message["type"] == "http.disconnect":
                                raise Rejected(400, "Request disconnected.")
                            chunk = message.get("body", b"")
                            if len(body) + len(chunk) > settings.max_body:
                                raise Rejected(413, "Request too large. Shorten the prompt or use fewer agents.")
                            body.extend(chunk)
                            if not message.get("more_body", False):
                                return
                    try:
                        await asyncio.wait_for(read_body(), settings.body_timeout)
                    except TimeoutError:
                        raise Rejected(408, "Request upload timed out.") from None
                    delivered = False
                    async def bounded_receive():
                        nonlocal delivered
                        if not delivered:
                            delivered = True
                            return {"type": "http.request", "body": bytes(body), "more_body": False}
                        return await receive()
                    await asyncio.wait_for(self.app(scope, bounded_receive, secured_send), settings.request_timeout)
                    return
            await self.app(scope, receive, secured_send)
        except Rejected as error:
            response = JSONResponse({"detail": error.detail}, status_code=error.status,
                headers={"Retry-After": str(error.retry)} if error.retry else None)
            await response(scope, receive, secured_send)
        except TimeoutError:
            if not started:
                await JSONResponse({"detail": "The run timed out. Some provider work may already have been charged; check provider usage before starting another run."}, status_code=504)(scope, receive, secured_send)
        except Exception:
            # Never log exception objects/tracebacks: they can contain keys,
            # validation input, provider headers/bodies, prompts or tokens.
            logging.getLogger(__name__).error("Unhandled application failure (details suppressed)")
            if not started:
                await JSONResponse({"detail": "The service could not complete this request. Try again later."}, status_code=500)(scope, receive, secured_send)
        finally:
            if keys:
                self.state.release(keys)
            if owner:
                # A session can expire/end in another tab while a run awaits
                # its providers. Do not leave newly-created orphaned state.
                with self.state.lock:
                    session = self.state.sessions.get(owner)
                    if session is None or session.expires <= monotonic():
                        self.state.continuations.discard_owner(owner)
