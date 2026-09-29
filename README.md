# governance-llm-web

governance-llm-web is a local research demo for configuring multi-agent deliberations through a form. It generates a Governance DSL policy, submits **synthetic** agent votes to the existing Python Governance Decision Engine, and shows the result with an audit trail. It makes no LLM provider calls and needs no accounts or API keys.

## Start the demo on Windows

You need [Conda](https://docs.conda.io/projects/conda/en/latest/user-guide/install/index.html) and an internet connection for the first installation. **Only this repository is needed.** Conda supplies Python, Node.js, and npm; pip installs [Governance DSL 0.1.2](https://pypi.org/project/governancedsl/0.1.2/) and [Governance Decision Engine 1.0.0](https://pypi.org/project/besser-governance-engine/1.0.0/) from PyPI. The two other repositories do not need to be cloned beside this one.

Open PowerShell in the `web-governance-llm` folder. You can open the folder in File Explorer and choose **Open in Terminal**. If `conda` is not recognized in PowerShell, run `conda init powershell` from Anaconda Prompt, then open a new PowerShell window.

### One-time setup

```powershell
conda env create -f environment.yml
conda activate governance-llm-web
python -m pip install -r services\orchestrator\requirements.txt
npm install
```

Both governance packages are pinned in [`services/orchestrator/requirements.txt`](services/orchestrator/requirements.txt). When newer releases are available, update those pins and rerun the compatibility tests before using them for a demo.

For later sessions, run `conda activate governance-llm-web` in **each** new terminal. You do not need to repeat the installation commands.
An existing `.venv` folder in this checkout is unused by these instructions.

### Terminal 1 — Python API and decision engine

```powershell
conda activate governance-llm-web
python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000
```

Keep this terminal open. To check that the API is ready, open [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health) in a browser. It should show `"status":"ok"`.

### Terminal 2 — Website

```powershell
conda activate governance-llm-web
npm run dev
```

Keep this terminal open too. Open the **Local** URL printed by Vite, usually [http://localhost:5173/](http://localhost:5173/). The website forwards `/api` requests to the Python API on port 8000. Stop either server later with **Ctrl+C** in its terminal.

## Walk through the demo

1. **Configure:** Select one of the three templates. Change the number of layers, agents, voting procedure, or deadline in days. The workflow map and exact generated Governance DSL update as you edit the form.
2. **Simulate:** Choose a synthetic scenario and click **Run with engine**. Use **Step**, **Play**, or **Show all** to inspect the deliberation trace.
3. **Audit trail:** See each phase's votes and decision, the overall engine result, the run status, reason codes, dissent, and synthetic source references. Click **Export audit JSON** to save the record.

For a short demonstration, try **Independent panel → Supported claim** (accepted), then **Unsupported claim** (rejected), **Evidence gap** (abstained), and **Health risk signal** (human review). The **Consensus & dissent → Material disagreement** combination shows preserved objections and escalation.

## What the demo does and does not execute

The Python API compiles the form again, parses the resulting Governance DSL, and uses the existing Decision Engine to evaluate complete synthetic ballots. The UI distinguishes the engine's accepted/rejected result from an application-level abstention or human-review status.

Deadlines are always present in the generated policy and can currently be set to **1–365 whole days** per layer. This demo does **not** wait for real time to elapse: an incomplete ballot shows a clearly labeled *scripted deadline* and receives no governed accept/reject decision. Seconds and minutes are not yet accepted by the existing DSL grammar. The health scenario uses synthetic data and is not medical advice.

## If something does not start

- **Website says it cannot reach the local Python API:** Check that Terminal 1 is still running and that the [health URL](http://127.0.0.1:8000/api/health) responds.
- **`conda` is not recognized:** Initialize PowerShell from Anaconda Prompt with `conda init powershell`, then reopen PowerShell.
- **A governance package is missing:** Activate `governance-llm-web`, then repeat `python -m pip install -r services\orchestrator\requirements.txt`.
- **`npm` is not recognized:** Activate `governance-llm-web`; Node.js and npm are part of `environment.yml`.
- **Optional NLTK or agent-framework warnings appear:** If the health URL responds and the simulation runs, those warnings do not prevent this demo.
- **Port 5173 is busy:** Open the different Local URL that Vite prints. The Python API must remain on port 8000 unless you also update the proxy in `vite.config.ts`.
