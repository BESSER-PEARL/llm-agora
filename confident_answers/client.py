"""Stable async entry point; no FastAPI, frontend, or demo dependencies."""
from collections.abc import Mapping
from pydantic import SecretStr
from . import providers
from .models import AgentConfig, ContinueRunRequest, Provider, RunConfig, RunRequest, RerunReviewsRequest
from .results import ModelInfo, RunResult
from .run import Completion, continue_run, continue_workflow, execute_run, execute_workflow, rerun_reviews
from .store import ContinuationStore


class ConfidentAnswers:
    """One application's credentials and isolated, short-lived retry state.

    Use one instance across an initial run and its continuation. ``completion``
    optionally supplies your own async model adapter instead of built-in HTTP.
    """

    def __init__(self, *, credentials: Mapping[Provider, str | SecretStr] | None = None,
                 completion: Completion | None = None, continuation_capacity: int = 32,
                 continuation_ttl_seconds: float = 900):
        self._credentials = {key: value if isinstance(value, SecretStr) else SecretStr(value)
                             for key, value in (credentials or {}).items()}
        self._completion = completion
        self._store = ContinuationStore(capacity=continuation_capacity, ttl_seconds=continuation_ttl_seconds)
        self._closed = False

    def _ensure_open(self):
        if self._closed:
            raise RuntimeError("ConfidentAnswers client is closed")

    async def __aenter__(self):
        self._ensure_open()
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        await self.aclose()

    async def aclose(self):
        """Discard retained credentials and pending retries after work finishes."""
        self._credentials.clear()
        self._store.clear()
        self._completion = None
        self._closed = True

    async def validate_provider(self, provider: Provider, *, key: str | None = None) -> list[ModelInfo]:
        """Validate/discover without generation; save a replacement key only on success."""
        self._ensure_open()
        if provider not in providers.PROVIDERS:
            raise ValueError("Unsupported provider")
        secret = key if key is not None else self._credentials.get(provider, SecretStr("")).get_secret_value()
        models = await providers.list_models(provider, secret)
        if not models:
            raise providers.ProviderError("No available text models were found")
        result = [ModelInfo.model_validate(item) for item in models]
        if key is not None:
            self._credentials[provider] = SecretStr(key)
        return result

    async def run(self, config: RunConfig | dict) -> RunResult:
        self._ensure_open()
        config = RunConfig.model_validate(config)
        if self._completion is not None:
            result = await execute_workflow(config, self._completion, store=self._store)
        else:
            result = await execute_run(RunRequest(config=config, credentials=self._credentials), store=self._store)
        return RunResult.model_validate(result)

    async def continue_run(self, token: str, *, retry: bool) -> RunResult:
        self._ensure_open()
        request = ContinueRunRequest(retry=retry, credentials=self._credentials)
        if self._completion is not None:
            state = self._store.load(token, "live", consume=True)
            result = await continue_workflow(state, self._completion, retry=request.retry, store=self._store)
        else:
            result = await continue_run(token, request, store=self._store)
        return RunResult.model_validate(result)

    async def rerun_reviews(self, token: str, *, reviewers: list[AgentConfig] | list[dict]) -> RunResult:
        """Reconfigure reviewers after a failed review phase, reusing original answers."""
        self._ensure_open()
        request = RerunReviewsRequest(reviewers=reviewers, credentials=self._credentials)
        result = await rerun_reviews(token, request, store=self._store, complete=self._completion)
        return RunResult.model_validate(result)
