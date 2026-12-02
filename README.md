# LLM Agora

LLM Agora is a local demonstrator for exploring how governance policies select among answers written by LLM agents.
Solution agents answer the same prompt independently, and reviewers choose a candidate or abstain.
The app translates the policy settings into [Governance DSL](https://github.com/BESSER-PEARL/governanceDSL), and the [Governance Decision Engine](https://github.com/BESSER-PEARL/GovernanceDecisionEngine) evaluates the ballot.
You can inspect the candidate answers, the reviewers’ choices, and the decision.
When a candidate wins, the app returns its original answer.

The app uses a [React/TypeScript frontend](src/), a [Python/FastAPI HTTP adapter](services/orchestrator/), and the reusable [confident_answers Python package](confident_answers/). The Python package runs independently of the website.

## Run locally

Use Python 3.12 and Node.js 20.19+ or 22.12+. After cloning the repository, run all commands from its root directory.

```sh
python --version
python -m venv .venv
```

On Windows, use `py -3.12 -m venv .venv` if `python` selects a different version.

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

## Try the offline demo

Use `npm run dev:offline` instead of `npm run dev` to start both servers and open `/?offline=1`. When running the servers separately, open `/?offline=1` on the Vite address. After dependency installation, no internet access, model services, or API keys are needed.

Choose a scenario and click **Run** to inspect the result. In **Plurality: below half**, Answer 2 wins with two of five valid votes. **Reload preset** restores the scenario inputs; **Exit demo** returns to live mode.

Presets supply artificial answers and reviews; the real governance engine calculates outcomes. They cover all four policies, ties, abstentions, thresholds, missing reviews, and generation failures. Separate presets simulate connection and request errors. Demo inputs are in [fixtures/demo/scenarios.json](fixtures/demo/scenarios.json); tests compare engine results with [expected outcomes](fixtures/demo/expected-results.json).

## Governance behavior

Only successful solution answers enter the ballot; at least two are required. Reviewers receive candidate IDs and answer text, without provider identities or other reviewers' choices. The engine owns all counting and winner selection.

**Built-in presets**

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

The governance engine evaluates a separate hypothetical closed snapshot from the available reviews. For the built-in plurality preset only, the full-participation requirement is relaxed to one valid choice so the current unique leader can be shown. Majority still uses valid choices, excluding abstentions; absolute majority still uses the entire eligible reviewer panel, including missing reviewers and abstentions. Leader-driven selection still requires the designated leader's valid choice; advisory votes cannot replace it. Missing reviews are never invented as abstentions. The preview does not close or mutate the authoritative ballot, and hypothetical closure timestamps are not returned as real events.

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

[Python API reference](docs/python-api.md) · [HTTP API and hosting reference](docs/http-api.md)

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
