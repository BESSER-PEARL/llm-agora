# LLM Agora

LLM Agora is a demonstrator for exploring how governance policies select among answers written by LLM agents.
Solution agents answer the same prompt independently, and reviewers choose a candidate or abstain.
The app translates the policy settings into [Governance DSL](https://github.com/BESSER-PEARL/governanceDSL), and the [Governance Decision Engine](https://github.com/BESSER-PEARL/GovernanceDecisionEngine) evaluates the ballot.
You can inspect the candidate answers, the reviewers’ choices, and the decision.
When a candidate wins, the app returns its original answer.

## Use LLM Agora

Open [LLM Agora online](https://llm-agora.besser-pearl.org/) or follow the [local setup](#run-locally) to run the app on your machine.

Watch a complete run, from connecting a model provider to inspecting the selected answer and reviewer votes:

[llm-agora-walkthrough-v2.webm](https://github.com/user-attachments/assets/1ec7595a-5a3b-454d-9b5d-51c9be7b1547)

1. Open **Connections** and configure one or more providers.
2. Enter a prompt and, optionally, review criteria.
3. Choose 2–9 solution agents and 1–9 reviewers, with a model for each.
4. Choose a [governance preset](#governance-behavior) or [upload a governance file](#import-a-governance-file), then click **Run**.
5. Inspect the result, candidate answers, and reviewers’ choices.

### Connect model providers

Enter an API key for OpenAI, Anthropic, or Command Code in **Connections**. The app validates the key before adding the connection. Model access and credits are checked when running, and model calls, including approved retries, can incur provider charges.

Get Command Code keys from Studio. LLM Agora loads the provider’s public catalog and lists the models that support chat or messages. [Command Code Provider API](https://commandcode.ai/docs/provider)

API keys stay in browser memory. The hosted app sends required keys to the backend over HTTPS, and the backend forwards them to the matching providers. The app keeps keys out of browser storage, run results, continuation state, and application logs. Refreshing disconnects providers. **End session** also revokes the browser session and its pending retries. Model providers and proxies may retain request data according to their own policies or configuration.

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

Open the address printed by Vite, normally [http://127.0.0.1:5173/](http://127.0.0.1:5173/), and follow the same [app workflow](#use-llm-agora). Press Ctrl+C to stop both servers. The launcher uses the repository's `.venv` automatically when present. Otherwise, it uses Python from your PATH. Activate your Conda environment first if using Conda.

### Connect Ollama or LiteLLM

The backend discovers models from Ollama at `http://127.0.0.1:11434` or an OpenAI-compatible LiteLLM proxy at `http://127.0.0.1:4000`. Set `OLLAMA_BASE_URL` or `LITELLM_BASE_URL` before starting the API to use a different address. Hosted mode disables both connections by default.

### Try the offline demo

Use the offline demo to explore how policies select an answer without connecting a model provider. After installing the local dependencies, run `npm run dev:offline`, choose a scenario, and click **Run**.

The demo supplies simulated answers and reviews, and the governance engine evaluates them.

## Governance behavior

The ballot needs at least two successful answers. Reviewers see the answer text and candidate IDs, with provider identities and other reviewers’ choices hidden.

| Policy | Selection rule |
| --- | --- |
| Most votes (plurality) | The answer with the most votes wins, even below 50%. Every reviewer must cast a valid vote. |
| Majority | The leading answer must exceed the threshold as a share of votes cast for an answer. |
| Absolute majority | The leading answer must exceed the threshold as a share of all eligible reviewers, including those who abstain. |
| Leader-driven | The designated reviewer decides. Other reviews are advisory. |

Both majority presets default to 50% and accept unanimity at a 100% threshold. A tie for first place leaves a voting preset without a winner. For the research behind the policies and decision engine, see the [publications below](#about).

### Import a governance file

In live mode, click **Upload governance file** next to the **Governance** dropdown. Choose a UTF-8 text file up to 32 KB containing one `MajorityPolicy`, `AbsoluteMajorityPolicy`, or `LeaderDrivenPolicy` with an `ElementList`.

The app validates the policy, sets the solution count, and adds any required reviewer slots. Reviewers outside the policy are advisory. Select a preset from the dropdown to switch back. [Example policy for two solutions and three reviewers](fixtures/governance.txt)

### Recover a failed review phase

A **Partial decision** shows the votes received so far and, when possible, a provisional winner. When **Run reviews only** is available, adjust the reviewers or their connections and start a fresh review round against the saved answers under the same policy. [Results, errors, and retries](docs/python-api.md#results-errors-and-retries)

## Reuse in another project

The app uses a [React/TypeScript frontend](src/), a [Python/FastAPI HTTP adapter](services/orchestrator/), and the reusable [llm-agora Python package](llm_agora/). The Python package runs independently of the website.

| Integration | Use when | Requirements |
| --- | --- | --- |
| Import `llm_agora` | Your application runs Python and should own execution and retry state | Python 3.12+, the package and its engine dependencies; no browser, Node.js, or HTTP server |
| Call the HTTP API | Your application uses another language or runs in a separate process | A running backend; any HTTP client |

Both paths use the same provider adapters, reviewer validation, policy compiler, and governance engine.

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
