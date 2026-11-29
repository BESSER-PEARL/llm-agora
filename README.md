# Confident answers

Confident Answers is a local demonstrator for exploring how governance policies select among answers written by LLM agents.
Solution agents answer the same prompt independently, and reviewers choose a candidate or abstain. 
The app translates the policy settings into [Governance DSL](https://github.com/BESSER-PEARL/governanceDSL), and the [Governance Decision Engine](https://github.com/BESSER-PEARL/GovernanceDecisionEngine) evaluates the ballot. 
You can inspect the candidate answers, the reviewers’ choices, and the decision. 
When a candidate wins, the app returns its original answer.

The app uses a [React/TypeScript frontend](src/) and a [Python/FastAPI backend](services/orchestrator/).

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

To run the servers separately, use `python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000` in an activated Python environment and `npm run dev:frontend` in another terminal.

## Try the offline demo

Use `npm run dev:offline` instead of `npm run dev` to start both servers and open `/?offline=1`. After dependency installation, no internet access, model services, or API keys are needed.

Choose a scenario and click **Run** to inspect the result. **Reload preset** restores the scenario inputs; **Exit demo** returns to live mode.

Presets supply artificial answers and reviews; the real governance engine calculates outcomes. They cover all four policies, ties, abstentions, thresholds, missing reviews, and generation failures. Separate presets simulate connection and request errors. Demo inputs are in [fixtures/demo/scenarios.json](fixtures/demo/scenarios.json); tests compare engine results with [expected outcomes](fixtures/demo/expected-results.json).

## Run with models

1. Open **Connections** and configure one or more providers.
2. Enter a prompt and, optionally, review criteria.
3. Choose 2-5 solution agents and 1-5 reviewers, with a model for each.
4. Choose a governance policy and its threshold or leader, then click **Run**. Inspect the selected answer, candidate answers, and reviewer choices.

| Provider | Setup |
| --- | --- |
| OpenAI / Anthropic | The key is validated with the provider's authenticated model-list endpoint before adding the connection. Models come from bundled catalogs; individual model access and credits are checked when running. |
| Command Code | Enter a Command Code API key from Studio. The key is validated before adding the connection, using the same non-generating identity check as the official CLI. Models are then loaded from the public catalog. Individual model access and credits are checked when running. |
| Ollama | Start a local service at `http://127.0.0.1:11434`; models are discovered from it. |
| LiteLLM | Start an OpenAI-compatible proxy at `http://127.0.0.1:4000`; models are discovered from it. |

Set `OLLAMA_BASE_URL` or `LITELLM_BASE_URL` before starting the API to change those addresses. Hosted model calls, including approved retries, can incur provider charges.

Command Code connects to `https://api.commandcode.ai/provider/v1` using Bearer authentication. Create a key in [Command Code Studio](https://commandcode.ai/docs/provider), then select **Command Code** in **Connections**, enter the key, and click **Connect provider**. The app uses each model's advertised Chat Completions or Messages endpoint for both solution agents and reviewers. Decision-only models are excluded. Reviewers use locally validated JSON instructions rather than assuming structured-output support. API usage requires eligible plan allowance or credits; see the [Provider API documentation](https://commandcode.ai/docs/provider).

API keys stay in browser memory until a request needs them, pass through the backend to the matching provider, and are not saved in browser storage, run results, continuation state, or application logs. Refreshing disconnects providers. Provider and proxy logging policies apply to requests sent to them.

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

Results distinguish **Answer generation failed**, **Review incomplete** (the engine is pending because eligible reviews are missing), and **No answer selected** (a closed ballot without a winner). An incomplete run collects no further reviews after the configured attempts.

## Prototype limits

Use a single API worker. Runs are held in memory, with no durable history or job queue. Pending retry decisions expire after 15 minutes and can be evicted when capacity is reached. Refreshing the browser or restarting the API loses the ability to continue a run. There is no browsing or URL verification, iterative consensus, fallback selection, or weighted voting.

## Verify

```sh
npm test
npm run build
python -m pytest services/orchestrator -q
python -m pip check
```

Run these commands with the Python environment activated. Backend tests use stubbed provider responses with the real packaged engine and make no paid model calls.
