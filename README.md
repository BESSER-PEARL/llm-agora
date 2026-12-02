# Confident answers

Confident Answers is a local demonstrator for exploring how governance policies select among answers written by LLM agents.
Solution agents answer the same prompt independently, and reviewers choose a candidate or abstain.
The app translates the policy settings into [Governance DSL](https://github.com/BESSER-PEARL/governanceDSL), and the [Governance Decision Engine](https://github.com/BESSER-PEARL/GovernanceDecisionEngine) evaluates the ballot.
You can inspect the candidate answers, the reviewers’ choices, and the decision.
When a candidate wins, the app returns its original answer.

The app uses a [React/TypeScript frontend](src/), a [Python/FastAPI HTTP adapter](services/orchestrator/), and the reusable [confident_answers Python package](confident_answers/). The Python package runs independently of the website.

## Run locally

Use Python 3.12 and Node.js 20.19+ or 22.12+. After cloning the repository, run all commands from its root directory.

```sh
python -m venv .venv
```

Activate the environment:

- Windows PowerShell: `.\.venv\Scripts\Activate.ps1`
- macOS/Linux: `source .venv/bin/activate` (use `python3` above if needed).

Then install dependencies:

```sh
python -m pip install -r services/orchestrator/requirements.txt
npm ci
```

The Python requirements install the bundled [BESSER engine development wheel](packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl), which provides the choice-voting API. No separate engine checkout is needed. Alternatively, create and activate the Conda environment in [environment.yml](environment.yml), then run the same dependency installation commands.

Start the API and website together:

```sh
npm run dev
```

Open the address printed by Vite, normally [http://127.0.0.1:5173/](http://127.0.0.1:5173/). Press Ctrl+C to stop both servers. The launcher uses the repository's `.venv` automatically when present; otherwise it uses Python from your PATH (activate your Conda environment first if using Conda). If either server exits, the other is stopped too.

Development mode accepts loopback callers. To run the servers separately, use `python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000` in an activated Python environment and `npm run dev:frontend` in another terminal.

## Try the offline demo

Use `npm run dev:offline` instead of `npm run dev` to start both servers and open `/?offline=1`. When running the servers separately, open `/?offline=1` on the Vite address. After dependency installation, no internet access, model services, or API keys are needed.

Choose a scenario and click **Run** to inspect the result. **Reload preset** restores the scenario inputs; **Exit demo** returns to live mode.

Presets supply artificial answers and reviews; the real governance engine calculates outcomes. They cover all four policies, ties, abstentions, thresholds, missing reviews, and generation failures. Separate presets simulate connection and request errors. Demo inputs are in [fixtures/demo/scenarios.json](fixtures/demo/scenarios.json); tests compare engine results with [expected outcomes](fixtures/demo/expected-results.json).

## Run with models

1. Open **Connections** and configure one or more providers.
2. Enter a prompt and, optionally, review criteria.
3. Choose 2–9 solution agents and 1–9 reviewers, with a model for each. These upper limits apply only to the website; the Python library and HTTP API have no upper agent-count limit.
4. Choose a governance policy and its threshold or leader, then click **Run**. Inspect the selected answer, candidate answers, and reviewer choices.

| Provider | Setup |
| --- | --- |
| OpenAI / Anthropic | The key is validated with the provider's authenticated model-list endpoint before adding the connection. Models come from bundled catalogs; individual model access and credits are checked when running. |
| Command Code | Enter a Command Code API key from Studio. The key is validated before adding the connection, using the same non-generating identity check as the official CLI. Models are then loaded from the public catalog. Individual model access and credits are checked when running. |
| Ollama | Start a local service at `http://127.0.0.1:11434`; models are discovered from it. |
| LiteLLM | Start an OpenAI-compatible proxy at `http://127.0.0.1:4000`; models are discovered from it. |

Set `OLLAMA_BASE_URL` or `LITELLM_BASE_URL` before starting the API to change those addresses. Hosted mode disables both host-local providers by default. Hosted model calls, including approved retries, can incur provider charges.

Command Code connects to `https://api.commandcode.ai/provider/v1` using Bearer authentication. Create a key in [Command Code Studio](https://commandcode.ai/docs/provider), then select **Command Code** in **Connections**, enter the key, and click **Connect provider**. The app uses each model's advertised Chat Completions or Messages endpoint for both solution agents and reviewers. Decision-only models are excluded. Reviewers use locally validated JSON instructions rather than assuming structured-output support. API usage requires eligible plan allowance or credits; see the [Provider API documentation](https://commandcode.ai/docs/provider).

API keys stay in browser memory until a request needs them, pass through the backend to the matching provider, and are not saved in browser storage, run results, continuation state, or application logs. Refreshing disconnects providers. **End session** also revokes the browser session and its pending retries. Provider and proxy logging policies apply to requests sent to them.

## Governance behavior

Only successful solution answers enter the ballot; at least two are required. Reviewers receive candidate IDs and answer text, without provider identities or other reviewers' choices. The engine owns all counting and winner selection.

| Policy | Selection rule |
| --- | --- |
| Most votes (plurality) | The unique highest count wins, even below 50%. Every reviewer must make a valid choice; abstentions do not satisfy its full quorum. |
| Majority | The unique highest count must exceed the threshold as a share of valid choices, excluding abstentions. Default: 50%. |
| Absolute majority | The unique highest count must exceed the threshold as a share of all eligible reviewers, including abstentions. Default: 50%. |
| Leader-driven | The designated reviewer's choice wins; other reviews are advisory. An abstaining leader selects no answer; a missing or invalid leader review leaves the run incomplete. |

Thresholds accept 0-100%. Ties never select a winner, and threshold policies require at least one valid choice. Exactly meeting a threshold fails, except that unanimity passes at 100% under the engine's boundary convention.

Each solution and reviewer runs once initially. Invalid completed reviews prompt a choice to retry only those reviewers once or continue without retry; successful answers and valid reviews are preserved. Provider failures, refusals, and incomplete responses do not trigger this retry. Invalid or failed reviews remain missing; abstention requires a validated `null` choice.

Results distinguish **Answer generation failed**, **Review incomplete** (the engine is pending because eligible reviews are missing), and **No answer selected** (a closed ballot without a winner). No additional provider calls happen automatically after those attempts.

An incomplete review round also displays a **Partial decision**, including received vote counts, missing reviewers, and the provisional answer when one can be selected. This is explicitly provisional: the authoritative ballot remains pending, and the final `winner` stays `null`. A tie, insufficient votes, or an unmet threshold is shown as no provisional selection. Computing this preview makes no model calls.

The governance engine evaluates a separate hypothetical closed snapshot from the available reviews. For provisional plurality only, its full-participation requirement is relaxed to one valid choice so the current unique leader can be shown. Majority still uses valid choices, excluding abstentions; absolute majority still uses the entire eligible reviewer panel, including missing reviewers and abstentions. Leader-driven selection still requires the designated leader's valid choice; advisory votes cannot replace it. Missing reviews are never invented as abstentions. The preview does not close or mutate the authoritative ballot, and hypothetical closure timestamps are not returned as real events.

### Import a governance file

In live mode, click **Upload governance file** next to the **Governance** dropdown and select a UTF-8 text file up to 32 KB containing one raw Governance DSL policy. You can use a WME text export that meets the ballot requirements below or try the [example for two solutions and three reviewers](fixtures/governance.txt). After validation, the app sets the solution count from the policy and adds any reviewer slots it needs. You can adjust the counts afterward. To run, the solution count must match the policy, and the reviewer panel must include every reviewer ID named in it. Select a preset from the dropdown to switch back.

The engine accepts one standalone `MajorityPolicy`, `AbsoluteMajorityPolicy`, or `LeaderDrivenPolicy` with an `ElementList`. List consecutive solution IDs starting with `solution_1`, and use reviewer IDs directly in the participant list. Reviewers outside that list are advisory. The policy can set `MinParticipants`, a `Deadline`, and the applicable vote-share ratio. Relative deadlines start when the run begins, and calendar dates mean midnight UTC. A failed solution is removed from the ballot after generation. Review-only reruns keep the imported policy and start a fresh review round.

Python and HTTP clients can use the same path by setting `strategy` to `imported` and passing the file contents as `governancePolicy` in the run configuration.

### Recover a failed review phase

For live runs with at least two generated answers, a failed or invalid review that leaves no final winner exposes **Run reviews only** directly beside the original **Run** button. Choose replacement models or adjust the count in the existing **Reviewers** controls; use **Connections** to add a provider or update a key. Reviewer and connection changes preserve the saved answers. **Run reviews only** starts a new review round against those answers, while **Run** starts the entire chain with new answers.

This reruns the entire chosen reviewer panel, replacing previous votes; it never reruns solution agents. The original prompt, solution outputs, review criteria, and governance rule remain fixed. Under leader-driven governance, the designated reviewer ID must remain in the new panel. Editing the prompt, criteria, solution agents, or governance rule, or starting a full run, clears the recovery result from the page. A partial winner is named in the outcome headline, for example **Answer 2 wins — partial decision**, while the review-only action remains available.

If a formatting-confirmation dialog is open, retry those invalid responses or continue without retry first; review reconfiguration is available after the round finishes unsuccessfully. Each failed replacement round can offer another explicit review-only rerun. Reviewer requests still consume tokens, but answer-generation requests are avoided. Saved answers are retained in the backend for up to 15 minutes, subject to the bounded retry-store capacity; refresh loses the browser's reference and a backend restart loses the saved state. This recovery flow is separate from the fixed offline demo scenarios.

## Reuse in another project

There are two integration options:

| Integration | Use when | Requirements |
| --- | --- | --- |
| Import `confident_answers` | Your application runs Python and should own execution and retry state | Python 3.12+, the package and its engine dependencies; no browser, Node.js, or HTTP server |
| Call the HTTP API | Your application uses another language or runs in a separate process | A running backend; any HTTP client |

Both paths use the same provider adapters, reviewer validation, policy compiler, and governance engine. The API chooses among the original successful answers; it does not synthesize a new answer from them.

### Install the Python library

The distribution is named `confident-answers`; the import is `confident_answers`. It is built from this repository, not assumed to be published on PyPI. The required engine version is currently supplied as a separate wheel in `packages/`.

From **your other project's activated Python environment**, install the engine wheel and this repository using absolute paths:

```powershell
python -m pip install "C:/repos/web-governance-llm/packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl"
python -m pip install "C:/repos/web-governance-llm"
```

On macOS/Linux, substitute the absolute path to your checkout. Use `pip install -e /path/to/web-governance-llm` for an editable development installation. After installation, imports work from any directory; you do not need to copy `services/`, `config/`, or the demo fixtures. Model catalogs are included in the Python package.

To distribute a built wheel, run this from the repository root:

```sh
python -m pip wheel . --no-deps --wheel-dir .artifacts/wheels
```

Deliver the resulting `confident_answers-0.1.0-py3-none-any.whl` together with `packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl`. Install both in the consuming environment:

```sh
python -m pip install /path/to/besser_governance_engine-1.1.0.dev1-py3-none-any.whl /path/to/confident_answers-0.1.0-py3-none-any.whl
```

Pip installs the remaining declared dependencies. An entirely offline installation also needs wheels for those dependencies. The library does not require FastAPI or Uvicorn. The `server` and `test` extras supply dependencies for developing/running this repository's HTTP adapter and tests; the adapter and demo fixtures themselves remain in the checkout.

### Run from Python

Use the public exports from `confident_answers`; imports under `services.orchestrator` are legacy compatibility paths. This complete example validates an OpenAI key, uses a catalog model, runs two solution agents and a reviewer, and explicitly declines a retry if a reviewer returns invalid JSON:

```python
import asyncio
import os

from confident_answers import AgentConfig, ConfidentAnswers, RunConfig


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

### Client methods and configuration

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

The Python library and HTTP API accept any number of solution agents and reviewers, with minimums of two solutions and one reviewer. Only the website caps each group at nine. IDs must remain sequential (`solution_1`, `solution_2`, …, `solution_10`, … and `reviewer_1`, …). The prompt must be nonempty and at most 20,000 characters; optional criteria allow up to 4,000 characters. Policies are `plurality`, `majority`, `absolute_majority`, and `leader_driven`. For threshold policies, `ratio` is between 0 and 1; for leader-driven selection, set `leaderId` to an existing reviewer ID. See **Governance behavior** above for exact counting rules. Execution still limits concurrent model calls to five per run, scheduling additional agents as slots become available; this does not limit the number of configured agents. Provider context limits and available memory still apply to large runs.

Validation confirms that the credential is accepted by the validation endpoint. It does not guarantee generation permissions, credit availability, or access to every catalog model. A restricted key must permit the validation endpoint as well as the generation endpoint you intend to use.

### Results, errors, and retries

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

Invalid configuration raises `pydantic.ValidationError`. Setup/authentication errors raise the exported `ProviderError`; expired, already-used, or wrong-client continuation tokens raise `ContinuationError`. During a run, individual provider failures are normally recorded in `solutions` or `reviews` rather than raised: inspect the result even when `await client.run(...)` returns successfully. `ProviderRefusal` is a `ProviderError` subtype. Unexpected integration/engine errors propagate to the caller.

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

### Supply your own model-calling function

If your project already calls models, pass an async `completion` callback. The built-in provider HTTP adapters are then bypassed, while review validation and the governance engine remain active. The callback receives `(agent, prompt, instructions, reviewer)` and returns a string:

```python
from confident_answers import ConfidentAnswers, ProviderError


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

### Call the HTTP API from another application

Run the adapter from this checkout, with the repository's Python requirements installed:

```sh
python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000
```

HTTP clients can call the adapter directly. Bootstrap a session with `GET /api/session` and keep its cookie. Send the cookie, the response's `csrfToken` as `X-CSRF-Token`, and the configured origin on writes. Response details follow the `RunResult` contract described above.

| Method and path | Request | Response |
| --- | --- | --- |
| `GET /api/health` | None | Provider metadata and engine availability |
| `GET /api/session` | Same-origin request | Session cookie and `{ "csrfToken": "..." }` |
| `DELETE /api/session` | Session cookie and CSRF header | Revokes the session and its pending retries |
| `POST /api/models` | `{"provider": "openai", "key": "..."}` | `{"models": [...]}` only after successful validation |
| `POST /api/governance/validate` | `{"governancePolicy": "..."}` with optional `solutionCount` and `reviewerCount` to validate an existing setup | Policy ID, eligible reviewer IDs, minimum participation, required solution count, and minimum reviewer panel size |
| `POST /api/runs` | `{"config": {...}, "credentials": {"openai": "..."}}` | Run result, possibly awaiting a retry decision |
| `POST /api/runs/{token}/continue` | `{"retry": true, "credentials": {"openai": "..."}}` | Finalized run result |
| `POST /api/runs/{token}/reviews` | `{"reviewers": [{"id": "reviewer_1", "provider": "anthropic", "model": "..."}], "credentials": {"anthropic": "..."}}` | New review round using saved answers; use `reviewRecovery.token` from the previous result |

For `retry: false`, omit credentials. For `retry: true`, resend the keys needed by the affected reviewers. The backend does not retain keys between HTTP requests. Validation failures return HTTP 400, invalid request shapes return 422, unavailable continuations return 410, and an unavailable engine returns 503. Agent failures can appear in an HTTP 200 run result, so inspect `status` and the agent outputs.

For example, in a Node.js application (using the same configuration fields as the Python example):

```javascript
const base = 'http://127.0.0.1:8000';
const credentials = { openai: process.env.OPENAI_API_KEY };
const session = await fetch(`${base}/api/session`, { headers: { Origin: base } });
if (!session.ok) throw new Error('Could not start an API session');
const cookie = session.headers.get('set-cookie')?.split(';', 1)[0];
const { csrfToken } = await session.json();
if (!cookie || !csrfToken) throw new Error('Missing API session cookie or CSRF token');

async function post(path, body) {
  const response = await fetch(base + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Origin: base, Cookie: cookie, 'X-CSRF-Token': csrfToken },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail ?? 'API request failed');
  return data;
}

const { models } = await post('/api/models', {
  provider: 'openai', key: credentials.openai,
});
const model = models[0].model;
let result = await post('/api/runs', {
  credentials,
  config: {
    prompt: 'Compare JSON and CSV for a reporting application.',
    solutions: [1, 2].map(i => ({ id: `solution_${i}`, provider: 'openai', model })),
    reviewers: [{ id: 'reviewer_1', provider: 'openai', model }],
    strategy: 'plurality',
  },
});
if (result.status === 'awaiting_review_confirmation') {
  result = await post(`/api/runs/${encodeURIComponent(result.continuation.token)}/continue`, {
    retry: false,
  });
}
console.log(result.winner?.text ?? `${result.status}: ${result.reason}`);
```

The shipped frontend uses Vite's `/api` proxy in development. When hosting the built frontend, serve it and `/api` from the same HTTPS origin. Build with `npm run build`, then set `APP_MODE=hosted` and `APP_ORIGIN` to that HTTPS origin. Run one API worker and replica behind a trusted ingress that preserves the public host and scheme. Browser sessions are anonymous. Apply public traffic limits at the ingress and keep credential-bearing request bodies and headers out of ingress logs.

### Package structure and compatibility

`confident_answers` owns provider calls, input/result types, reviewer parsing, policy compilation, engine integration, and the public client. `services/orchestrator/server.py` supplies HTTP error/status handling; `demo.py` supplies repository-specific demo fixtures. The old core module paths under `services.orchestrator` remain compatibility shims. Both library and HTTP callers use the same core implementation, with no dependency from the library back to the frontend or HTTP adapter.

The public API is the exports in `confident_answers/__init__.py`. Other modules are implementation details. Version 0.1.0 retains the existing workflow constraints and JSON field names (including `schemaVersion`, `leaderId`, and `candidateId`). Pin the package and engine versions in consuming projects and review changes before upgrading.

## Prototype limits

Runs are held in memory. HTTP retry and review-recovery tokens are tied to the originating browser session and expire after 15 minutes. The API retains up to four pending entries per session and 32 per process. A session can replace its own oldest entry when it reaches its limit. Sessions expire after one hour by default, and expiry or **End session** purges that session's pending state. Refreshing the browser loses the page's run state. Restarting the API clears all sessions and pending runs. The app has no durable job queue, browsing, URL verification, iterative consensus, fallback selection, or weighted voting.

## Verify

```sh
npm test
npm run build
python -m pytest services/orchestrator tests -q
python -m pip check
```

Run these commands with the Python environment activated. Backend tests use stubbed provider responses with the real packaged engine and make no paid model calls.

## About

The demonstrator applies research on executable governance policies to selecting among answers from LLM agents. [BESSER project](https://besser-pearl.org/)

- **ACM TOSEM, 2026.** The journal article presents the Governance DSL and executable decision engine that the demonstrator uses. [A Framework for Defining and Enforcing Governance Policies in Human-Agent Software Development](https://doi.org/10.1145/3844953)
- **IEEE/ACM ASE, 2025.** The New Ideas and Emerging Results paper introduces the design and motivation for the Governance DSL. [Towards Automated Governance: A DSL for Human-Agent Collaboration in Software Projects](https://doi.org/10.1109/ASE63991.2025.00337) · [Open preprint](https://arxiv.org/abs/2510.14465)

If you use this demonstrator in your research, please cite the TOSEM article. GitHub's **Cite this repository** menu uses the metadata in [CITATION.cff](CITATION.cff).

**Project resources** · [MIT License](LICENSE.md) · [Governance](GOVERNANCE.md) · [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md)
