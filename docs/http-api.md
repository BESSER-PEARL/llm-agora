# HTTP API and hosting reference

## Start the API

Run the adapter from this checkout, with the repository's Python requirements installed:

```sh
python -m uvicorn services.orchestrator.server:app --host 127.0.0.1 --port 8000
```

Development mode accepts loopback callers. To run the servers separately, start the API with the command above and run `npm run dev:frontend` in another terminal.

## Sessions and requests

HTTP clients can call the adapter directly. Bootstrap a session with `GET /api/session` and keep its cookie. Non-browser clients send an allowed `Origin` header on that GET request. Send the cookie, the response's `csrfToken` as `X-CSRF-Token`, and the configured origin on writes. Response details follow the [`RunResult` contract](python-api.md#results-errors-and-retries).

## Endpoints

| Method and path | Request | Response |
| --- | --- | --- |
| `GET /api/health` | None | Provider metadata and engine availability |
| `GET /api/session` | Allowed `Origin` for non-browser clients | Session cookie and `{ "csrfToken": "..." }` |
| `DELETE /api/session` | Session cookie and CSRF header | Revokes the session and its pending retries |
| `POST /api/models` | `{"provider": "openai", "key": "..."}` | `{"models": [...]}` only after successful validation |
| `POST /api/governance/validate` | `{"governancePolicy": "..."}` with optional `solutionCount` and `reviewerCount` to validate an existing setup | Policy ID, eligible reviewer IDs, minimum participation, required solution count, and minimum reviewer panel size |
| `POST /api/runs` | `{"config": {...}, "credentials": {"openai": "..."}}` | Run result, possibly awaiting a retry decision |
| `POST /api/runs/{token}/continue` | `{"retry": true, "credentials": {"openai": "..."}}` | Finalized run result |
| `POST /api/runs/{token}/reviews` | `{"reviewers": [{"id": "reviewer_1", "provider": "anthropic", "model": "..."}], "credentials": {"anthropic": "..."}}` | New review round using saved answers; use `reviewRecovery.token` from the previous result |

For `retry: false`, omit credentials. For `retry: true`, resend the keys needed by the affected reviewers. The backend does not retain keys between HTTP requests. Validation failures return HTTP 400, invalid request shapes return 422, unavailable continuations return 410, and an unavailable engine returns 503. Agent failures can appear in an HTTP 200 run result, so inspect `status` and the agent outputs.

## Node.js example

For example, in a Node.js application (using the same configuration fields as the [Python example](python-api.md#run-from-python)):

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

Save this as an `.mjs` file to run it with Node.js.

## Hosting

The shipped frontend uses Vite's `/api` proxy in development. When hosting the built frontend, serve it and `/api` from the same HTTPS origin. Build with `npm run build`, then set `APP_MODE=hosted` and `APP_ORIGIN` to that HTTPS origin. Run one API worker and replica behind a trusted ingress that preserves the public host and scheme. Browser sessions are anonymous. Apply public traffic limits at the ingress and keep credential-bearing request bodies and headers out of ingress logs.
