# Governed answers

A local, no-code app: independent solution models answer a prompt, reviewers choose among those answers, and the Governance Decision Engine selects the winner.

## Run locally

Use Python 3.12 and Node.js 20.19+ or 22.12+. Run installation commands from this repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r services\orchestrator\requirements.txt
npm install
```

The supplied `environment.yml` is an alternative Conda environment. The requirements install the bundled `packages/besser_governance_engine-1.1.0.dev1-py3-none-any.whl`. It contains the authorized local engine change; version 1.0.0 on PyPI does not have the choice-ballot API. No sibling checkout or `PYTHONPATH` is required.

Start the API and website in separate terminals:

```powershell
# Terminal 1, with the Python environment activated
python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000

# Terminal 2
npm run dev -- --host 127.0.0.1
```

Open the address printed by Vite, normally [http://127.0.0.1:5173/](http://127.0.0.1:5173/). Both servers are required. Development mode accepts loopback callers only. Public hosting requires the hosted configuration and actual-host checks in `.claude/hosted-byok-implementation-2026-11-03.md`.

## Use

1. Open **Connections**, select a provider, and load its available models.
2. Enter a prompt and, optionally, review criteria.
3. Choose 2-5 solution agents and 1-5 reviewers, with a model for each.
4. Choose governance and its threshold or leader, then click **Run**. View the selected answer, all answers, and reviewer choices.

Solutions are generated once and every reviewer runs once. If any completed reviewer responses cannot be validated, a confirmation dialog offers **Retry N reviewers** or **Continue without retry**. Retry asks only those reviewers once more, using the same models, question, criteria, and candidate answers plus formatting instructions. Successful answers and valid reviews are preserved. Continue, Escape, or closing the dialog finishes without retrying. Invalid reviews remain missing; only an explicitly validated `null` choice counts as abstention. Provider failures, refusals, and incomplete provider responses do not trigger this dialog. A second invalid response finishes without another prompt.

The sun/moon button switches between light and dark mode. On your first visit the app follows your system appearance; an explicit choice is remembered locally. BESSER branding and the Sora font are served with the app, without external font requests.

Results distinguish **Answer generation failed** (too few answers to review), **Review incomplete** (the engine remains pending because eligible reviews are missing), and **No answer selected** (a closed ballot with a tie, an unmet threshold, or insufficient participation). Missing reviews and explicit abstentions are listed separately using the engine's results. Review cards distinguish invalid responses and failed requests, and identify the leader and advisory reviewers. Once the configured reviewer attempts finish, an incomplete run does not collect further reviews. A pending ballot is not shown as closed or expired.

Supported connections are OpenAI, Anthropic, Ollama, and an OpenAI-compatible LiteLLM proxy. Ollama defaults to `http://127.0.0.1:11434`; LiteLLM defaults to `http://127.0.0.1:4000`. Administrators can set `OLLAMA_BASE_URL` or `LITELLM_BASE_URL` before starting the API. Hosted mode disables both local providers unless `ALLOW_LOCAL_PROVIDERS=1` is deliberately set. Cloud providers need API keys. Running models can incur provider charges.

API keys live in browser memory and are not stored in localStorage, sessionStorage, continuation state, run results, or application logs. Initial requests include keys for the configured agents; approved retries resend only keys for the affected reviewers' providers. Continuing without retry sends no keys. Refreshing disconnects providers. Keys are sent only to their matching configured provider; a configured proxy may keep its own logs.

## Offline engine demo

Start the Python API as above, then run `npm run dev:offline` in the second terminal. This opens `/?offline=1`. Both servers are required; model services, API keys, and internet access are unnecessary.

The demo supplies artificial solution answers and reviewer responses. Each Run sends the selected preset to `/api/demo/runs`, where the real Governance Decision Engine calculates the counts and outcome using the same policy compilation and review validation as live runs. The banner identifies the artificial model inputs and shows the engine version after a run. There is no predefined-result fallback if the API or engine fails.

The 14 governance presets cover the four strategies, ties, abstentions, thresholds, missing reviews, and partial generation failure. A further preset checks the backend's insufficient-answer guard. The connection-error and request-error presets explicitly simulate communication failures; they do not evaluate a policy. Invalid completed responses use the same confirmation flow with artificial recovery responses and no provider access. Reviews that are still missing after continuing or retrying produce incomplete runs.

Choose a scenario, click **Run**, and inspect the result. **Reload preset** restores its fixed inputs after edits. Provider discovery in this mode is artificial and never calls a provider. **Exit demo** returns to live mode.

The **Leader: invalid choice** preset demonstrates a successful approved retry. **Reviews: invalid and failed** demonstrates an invalid recovery staying missing. Demo inputs live in `fixtures/demo/scenarios.json`, with optional `retryText` artificial recovery responses; otherwise the initial response repeats. Independent expected outcomes live in `fixtures/demo/expected-results.json` and are used only by tests; invalid-review expectations describe continuing without retry. This separates governance regressions from provider access and LLM-output problems.

## V1 boundary

The engine owns all counting and winner selection. The dropdown offers:

- **Most votes (plurality)**: the unique highest count wins, even below 50%. Every reviewer must make a valid choice; abstentions do not satisfy its full quorum. The server compiles this option to `MajorityPolicy` with `ElementList` and `ratio: 0.0`; the engine selects the winner in ordinary policy mode without an external plurality flag.
- **Majority** (`MajorityPolicy`): the unique highest count must exceed the selected ratio of valid choices. Abstentions do not enter the denominator. The default threshold is 50%.
- **Absolute majority** (`AbsoluteMajorityPolicy`): the unique highest count must exceed the selected ratio of all eligible reviewers, including abstentions. The default threshold is 50%.
- **Leader-driven** (`LeaderDrivenPolicy`): only the selected reviewer is a policy participant; their choice wins. All other reviewers still review independently and their reviews are advisory. A missing/invalid leader choice produces an incomplete ballot; abstaining produces no winner. No fallback is used.

Thresholds accept 0-100%. A tie never selects a winner, including at low thresholds. Exactly meeting a threshold fails, except unanimity also passes at 100%, matching the Boolean engine's boundary convention. Threshold policies require at least one valid choice. Failed or malformed eligible reviews remain missing and keep the ballot pending until its deadline; the app reports an incomplete run rather than waiting a day.

Only successful solution answers enter the ballot; at least two are required. Reviewers receive candidate IDs and original text, not provider identities or other reviewers' choices. The selected text is returned unchanged, not synthesized.

Runs use an in-memory workflow with a single-use continuation bound to an anonymous browser session when reviewer confirmation is needed. The backend retains the original inputs and validated choices, enforces the retry budget, and performs final engine evaluation. Pending continuations expire after 15 minutes; at most 32 are retained per API process and four per session. Only that session's oldest pending entry can be evicted; a full global store rejects additional pending entries. Sessions expire after one hour; **End session** revokes them and clears page connections/results. Restarting the API or refreshing the browser loses the page's ability to continue that run. Use a single API worker and replica. There is no durable history, job queue, or browsing/URL-verification tool. The engine supports deadlines, but this app does not wait a day for missing reviewers: it reports the ballot as pending and the run as incomplete. Iterative consensus, fallback, and weighted choice remain out of scope. Agent weighting differs from declared vote value in the Boolean engine, so no generic weight control is exposed. See `.claude/governance-options-2026-10-09.md` for the contract audit and explicit choice extensions.

## Verify

```powershell
npm test
npm run build
python -m pytest services/orchestrator -q
python -m pip check
```

Backend tests use stubbed provider responses with the real packaged engine. They do not make paid model calls. Implementation notes and visual verification are in `.claude/`.
