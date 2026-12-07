# Python API reference

## Install the Python library

The distribution is named `llm-agora`; the import is `llm_agora`. It is built from this repository, not assumed to be published on PyPI. The required engine version is currently supplied as a separate wheel in `packages/`.

To replace an earlier installation, run `python -m pip uninstall confident-answers` and update your imports to `llm_agora`.

From **your other project's activated Python environment**, install the engine wheel and this library from the root of the checkout.

```sh
python -m pip install ./packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl
python -m pip install .
```

Use `python -m pip install -e .` for an editable development installation. After installation, imports work from any directory; you do not need to copy `services/`, `config/`, or the demo fixtures. Model catalogs are included in the Python package.

To distribute a built wheel, run this from the repository root:

```sh
python -m pip wheel . --no-deps --wheel-dir .artifacts/wheels
```

Deliver the resulting `llm_agora-0.1.0-py3-none-any.whl` together with `packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl`. Install both in the consuming environment:

```sh
python -m pip install /path/to/besser_governance_engine-1.1.0.dev1-py3-none-any.whl /path/to/llm_agora-0.1.0-py3-none-any.whl
```

Pip installs the remaining declared dependencies. An entirely offline installation also needs wheels for those dependencies. The library does not require FastAPI or Uvicorn. The `server` and `test` extras supply dependencies for developing/running this repository's HTTP adapter and tests; the adapter and demo fixtures themselves remain in the checkout.

## Run from Python

Use the public exports from `llm_agora`; imports under `services.orchestrator` are legacy compatibility paths. This complete example validates an OpenAI key, uses a catalog model, runs two solution agents and a reviewer, and explicitly declines a retry if a reviewer returns invalid JSON:

```python
import asyncio
import os

from llm_agora import AgentConfig, ConfidentAnswers, RunConfig


async def main():
    async with ConfidentAnswers(
        credentials={"openai": os.environ["OPENAI_API_KEY"]}
    ) as client:
        models = await client.validate_provider("openai")
        model = models[0].model  # Choose a model your account can use.
        config = RunConfig(
            prompt="What storage format should a small reporting application use?",
            criteria="Prefer maintainability and explain tradeoffs.",
            solutions=[
                AgentConfig(id="solution_1", provider="openai", model=model),
                AgentConfig(id="solution_2", provider="openai", model=model),
            ],
            reviewers=[
                AgentConfig(id="reviewer_1", provider="openai", model=model),
            ],
            strategy="majority",
            ratio=0.5,
        )
        result = await client.run(config)

        if result.needs_confirmation:
            # The host application decides whether to authorize a paid retry.
            result = await client.continue_run(result.token, retry=False)

        if result.answer is not None:
            print(result.answer)
        else:
            print(result.status, result.reason)
        print(result.model_dump_json(indent=2, exclude_unset=True))


asyncio.run(main())
```

In an existing async application or notebook, call `await main()` instead of starting another event loop. Two agents may use the same model, or different models/providers. They still produce independent responses. Hosted generation and approved retries can incur provider charges.

## Client methods and configuration

| API | Behavior |
| --- | --- |
| `ConfidentAnswers(credentials=...)` | Copies provider keys into memory as secret values. It makes no network calls at construction. |
| `await client.validate_provider(provider)` | Checks the configured key and returns `list[ModelInfo]` without text generation. OpenAI/Anthropic use authenticated model-list endpoints; Command Code uses its identity endpoint before fetching the public catalog. Local providers use model discovery. |
| `await client.validate_provider(provider, key="...")` | Validates a replacement key and saves it only after successful validation/discovery. A failed replacement preserves the previous key. |
| `await client.run(config)` | Accepts `RunConfig` or a matching dictionary; returns `RunResult`. This does not automatically repeat the setup validation call. |
| `await client.continue_run(token, retry=True)` | Retries only invalid completed reviews once, preserving successful answers and valid reviews. |
| `await client.continue_run(token, retry=False)` | Finalizes the run without retrying invalid reviews. |
| `await client.rerun_reviews(token, reviewers=[...])` | Uses a `reviewRecovery.token` to start a new reviewer panel against saved answers after an unsuccessful review round. Requires only the new reviewers' credentials. |
| `await client.aclose()` | Clears retained keys and pending retry state. Called automatically when leaving `async with`. Do this after in-flight work has finished. |

Provider identifiers are `openai`, `anthropic`, `commandcode`, `ollama`, and `litellm`. Hosted providers require their own API keys; local Ollama/LiteLLM keys are optional. `OLLAMA_BASE_URL` and `LITELLM_BASE_URL` must be set **before importing the package**, because provider URLs are initialized at import time. Credentials are explicit; the library does not read provider-key environment variables automatically.

The Python library and HTTP API accept any number of solution agents and reviewers, with minimums of two solutions and one reviewer. Only the website caps each group at nine. IDs must remain sequential (`solution_1`, `solution_2`, …, `solution_10`, … and `reviewer_1`, …). The prompt must be nonempty and at most 20,000 characters; optional criteria allow up to 4,000 characters. The built-in policies are `plurality`, `majority`, `absolute_majority`, and `leader_driven`. For threshold policies, `ratio` is between 0 and 1; for leader-driven selection, set `leaderId` to an existing reviewer ID. For an imported policy, set `strategy` to `imported` and pass the raw Governance DSL as `governancePolicy`. [Governance behavior](../README.md#governance-behavior) Execution still limits concurrent model calls to five per run, scheduling additional agents as slots become available; this does not limit the number of configured agents. Provider context limits and available memory still apply to large runs.

Validation confirms that the credential is accepted by the validation endpoint. It does not guarantee generation permissions, credit availability, or access to every catalog model. A restricted key must permit the validation endpoint as well as the generation endpoint you intend to use.

## Results, errors, and retries

`RunResult` is a Pydantic model. Its useful fields and helpers are:

| Field/helper | Meaning |
| --- | --- |
| `answer` | Winning answer text, or `None` if no winner was selected. |
| `winner` | Typed `AgentOutput` for the winning solution, or `None`. |
| `solutions`, `reviews` | Agent outputs, statuses, reviewer choices, and attempt metadata. |
| `status`, `reason` | Overall outcome and explanation; do not assume every run selects a winner. |
| `decision` | The engine's decision dictionary, including counts and missing/abstaining reviewer IDs; `None` before evaluation or after generation failure. |
| `needs_confirmation`, `token` | Whether invalid reviewer output awaits your decision, and the token for continuing it. |
| `reviewRecovery`, `reviewRound` | Recovery token for reconfiguring a failed review round, when available, and the current review round (starting at 1). |
| `partialDecision` | For an incomplete ballot: provisional `status`, `reason`, `winner`, `counts`, `validVoteCount`, `missingReviewerIds`, and `abstainedReviewerIds`. This is separate from the authoritative `decision` and final `winner`. |
| `model_dump(mode="json", exclude_unset=True)` | A JSON-compatible dictionary for your application. |

Invalid run configuration fields raise `pydantic.ValidationError`. Invalid or incompatible imported Governance DSL raises `ValueError`. Setup/authentication errors raise the exported `ProviderError`; expired, already-used, or wrong-client continuation tokens raise `ContinuationError`. During a run, individual provider failures are normally recorded in `solutions` or `reviews` rather than raised: inspect the result even when `await client.run(...)` returns successfully. `ProviderRefusal` is a `ProviderError` subtype. Unexpected integration/engine errors propagate to the caller.

Each `ConfidentAnswers` instance owns its retry state. Keep that same instance alive until the initial run and any continuation finish. A token from one instance cannot be used by another. The defaults are a 15-minute TTL and capacity for 32 pending runs; customize them with `continuation_ttl_seconds` and `continuation_capacity`. Oldest pending runs are evicted when capacity is reached. Tokens are single-use, and simultaneous attempts cannot consume the same token twice.

Closing the client, restarting the process, expiry, or eviction makes its tokens unusable. There is no persistent retry store or cross-process coordination. For a web host embedding the library, keep clients in an appropriate application/session lifecycle; do not create a new client for every continuation request. No provider credentials or completion callback are stored inside the retry records, though the client retains its configured credentials and callback until closed.

To replace unavailable reviewers from Python, use the same client that produced the result:

```python
# Inside the same async-with block, after run() or continue_run():
if result.reviewRecovery is not None:
    available = await client.validate_provider(
        "anthropic", key=os.environ["ANTHROPIC_API_KEY"]
    )
    result = await client.rerun_reviews(
        result.reviewRecovery.token,
        reviewers=[AgentConfig(
            id="reviewer_1", provider="anthropic", model=available[0].model
        )],
    )
```

The replacement reviewers must have sequential IDs. For leader-driven runs include the original leader ID. The library keeps the original answers and criteria; callers cannot submit edited answers, votes, or governance through this API. Only reviewer provider calls occur. If the new round returns `needs_confirmation`, handle its formatting decision as usual. If it fails again, inspect the new `reviewRecovery` token. Every token is single-use and scoped to its operation; a formatting-continuation token cannot be used to reconfigure reviewers. Missing credentials or invalid reviewer configuration leave an unexpired token available for correction.

To inspect a partial result in Python, use `result.partialDecision.winner.text` when both `partialDecision` and its `winner` are present. `result.answer` intentionally remains `None` until a final winner is selected. HTTP callers receive the same information in `partialDecision`. The existing review-only rerun remains available even when a provisional answer is displayed; it reuses the saved solution outputs and may change the decision.

## Supply your own model-calling function

If your project already calls models, pass an async `completion` callback. The built-in provider HTTP adapters are then bypassed, while review validation and the governance engine remain active. The callback receives `(agent, prompt, instructions, reviewer)` and returns a string:

```python
from llm_agora import ConfidentAnswers, ProviderError


async def my_completion(agent, prompt, instructions, reviewer):
    # Call your application's model service here. Forward both prompt and
    # instructions. For reviewers, return the requested JSON as a string:
    # {"candidateId": "solution_1", "rationale": "Best fit"}
    # Use candidateId: null for an explicit abstention.
    try:
        return await my_model_service.generate(
            model=agent.model,
            system=instructions,
            prompt=prompt,
        )
    except MyServiceError:
        raise ProviderError("Model service unavailable") from None


# In an async function, with the RunConfig from the earlier example:
# async with ConfidentAnswers(completion=my_completion) as client:
#     result = await client.run(config)
```

`my_model_service` and `MyServiceError` are placeholders for your integration. Use a sanitized `ProviderError` for expected failures; its message becomes part of the result. The callback is responsible for transport timeouts, credentials, and output limits. Calls may execute concurrently (up to five at once within a run). The current `AgentConfig.provider` field still uses the built-in provider identifiers even when a custom callback handles execution. Setup validation is optional here and, if called, still uses the built-in provider adapter.

## Package structure and compatibility

`llm_agora` owns provider calls, input/result types, reviewer parsing, policy compilation, engine integration, and the public client. `services/orchestrator/server.py` supplies HTTP error/status handling; `demo.py` supplies repository-specific demo fixtures. The old core module paths under `services.orchestrator` remain compatibility shims. Both library and HTTP callers use the same core implementation, with no dependency from the library back to the frontend or HTTP adapter.

The public API is the exports in `llm_agora/__init__.py`. Other modules are implementation details. Version 0.1.0 retains the existing workflow constraints and JSON field names (including `schemaVersion`, `leaderId`, and `candidateId`). Pin the package and engine versions in consuming projects and review changes before upgrading.
