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

The supplied `environment.yml` is an alternative Conda environment. The requirements install the bundled `packages/besser_governance_engine-1.1.0.dev0-py3-none-any.whl`. It contains the authorized local engine change; version 1.0.0 on PyPI does not have the choice-ballot API. No sibling checkout or `PYTHONPATH` is required.

Start the API and website in separate terminals:

```powershell
# Terminal 1, with the Python environment activated
python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000

# Terminal 2
npm run dev -- --host 127.0.0.1
```

Open the address printed by Vite, normally [http://127.0.0.1:5173/](http://127.0.0.1:5173/). Both servers are required. Keep them bound to loopback; this prototype is not an authenticated public service.

## Use

1. Open **Connections**, select a provider, and load its available models.
2. Enter a prompt and, optionally, review criteria.
3. Choose 2-5 solution agents and 1-5 reviewers, with a model for each.
4. Click **Run**. View the selected answer, all answers, and reviewer choices.

The sun/moon button switches between light and dark mode. On your first visit the app follows your system appearance; an explicit choice is remembered locally. BESSER branding and the Sora font are served with the app, without external font requests.

Supported connections are OpenAI, Anthropic, Ollama, and an OpenAI-compatible LiteLLM proxy. Ollama defaults to `http://127.0.0.1:11434`; LiteLLM defaults to `http://127.0.0.1:4000`. Administrators can set `OLLAMA_BASE_URL` or `LITELLM_BASE_URL` before starting the API. Hosted providers need API keys. Running models can incur provider charges.

API keys live in browser memory, are passed to the local backend for each request, and are not stored in localStorage, sessionStorage, run results, or application logs. Refreshing disconnects providers. Keys are sent only to their matching configured provider; a configured proxy may keep its own logs.

## V1 boundary

**Most votes** is unweighted plurality: the unique highest count wins, even below 50%. The engine, not the browser or orchestrator, counts votes and selects the answer. Ties have no winner. Every reviewer must select a valid answer; explicit abstentions do not satisfy the quorum. Failed or malformed reviews remain missing and produce an incomplete run.

Only successful solution answers enter the ballot; at least two are required. Reviewers receive candidate IDs and original text, not provider identities or other reviewers' choices. The selected text is returned unchanged, not synthesized.

This is a single-request, in-memory workflow. There is no durable history, job queue, automatic retry, browsing/URL-verification tool, or resumed ballot. The engine supports deadlines, but this app does not wait a day for missing reviewers: it reports the ballot as pending and the run as incomplete. Consensus/fallback, weighted choice, and leader-driven choice are deferred rather than displayed as working options.

## Verify

```powershell
npm test
npm run build
python -m pytest services/orchestrator/test_run.py -q
python -m pip check
```

Backend tests use stubbed provider responses with the real packaged engine. They do not make paid model calls. Implementation notes and visual verification are in `.claude/`.
