import type { AgentConfig, Model, Provider, RunConfig, RunResult } from './run'
import { defaultOfflineScenario, matchesOfflineConfig, offlineDelayMs, offlineModels, type OfflineScenario } from './offline'

export type Connection = { id: Provider; name: string; keyRequired: boolean }
export const initialProviders: Connection[] = [
  { id: 'openai', name: 'OpenAI', keyRequired: true },
  { id: 'anthropic', name: 'Anthropic', keyRequired: true },
  { id: 'commandcode', name: 'Command Code', keyRequired: true },
  { id: 'ollama', name: 'Ollama (local)', keyRequired: false },
  { id: 'litellm', name: 'LiteLLM', keyRequired: false },
]
export const offlineProviders = initialProviders.map(item => ({ ...item, name: `${item.name} · Demo`, keyRequired: false }))
type Health = { providers: Connection[]; engine?: { available: boolean; version: string | null } }
export type ValidatedGovernance = {
  policyId: string
  reviewerIds: string[]
  minimumParticipants: number
  solutionCount: number
  minimumReviewerCount: number
}
export type ApiClient = {
  health: () => Promise<Health>
  models: (provider: Provider, key: string) => Promise<{ models: Model[] }>
  run: (config: RunConfig, credentials: Partial<Record<Provider, string>>) => Promise<RunResult>
  continueRun: (pending: RunResult, retry: boolean, credentials: Partial<Record<Provider, string>>) => Promise<RunResult>
  endSession: () => Promise<void>
  validateGovernance: (governancePolicy: string) => Promise<ValidatedGovernance>
  rerunReviews: (previous: RunResult, reviewers: AgentConfig[], credentials: Partial<Record<Provider, string>>) => Promise<RunResult>
}
function sessionEnded() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('governed-session-ended'))
}
function createRequester() {
  let session: Promise<{ csrfToken: string }> | undefined
  async function send<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(path, { ...init, credentials: 'same-origin', cache: 'no-store', redirect: 'error' })
      .catch(() => { throw new Error('The API is unavailable. Check your connection and try again.') })
    if (response.status === 204) return undefined as T
    const data = await response.json().catch(() => null)
    if (response.status === 401) { session = undefined; sessionEnded() }
    if (!response.ok || data === null) throw new Error(typeof data?.detail === 'string' ? data.detail : 'The API is unavailable.')
    return data
  }
  async function request<T>(path: string, body?: unknown): Promise<T> {
    if (body === undefined) return send<T>(path)
    // No automatic retry of a billable request or expired continuation.
    session ??= send<{ csrfToken: string }>('/api/session').catch(failure => { session = undefined; throw failure })
    const { csrfToken } = await session
    return send<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken }, body: JSON.stringify(body) })
  }
  return { request, endSession: async () => {
    session ??= send<{ csrfToken: string }>('/api/session').catch(failure => { session = undefined; throw failure })
    const { csrfToken } = await session
    await send<void>('/api/session', { method: 'DELETE', headers: { 'X-CSRF-Token': csrfToken } })
    session = undefined
    sessionEnded()
  } }
}
const delay = () => new Promise<void>(resolve => setTimeout(resolve, offlineDelayMs))
const neededCredentials = (providers: Provider[], credentials: Partial<Record<Provider, string>>) =>
  Object.fromEntries([...new Set(providers)].filter(provider => credentials[provider] !== undefined)
    .map(provider => [provider, credentials[provider]]))

function continueRun(request: ReturnType<typeof createRequester>['request'], offline: boolean, pending: RunResult, retry: boolean, credentials: Partial<Record<Provider, string>>) {
  if (!pending.continuation) return Promise.reject(new Error('This run has no pending reviewer decision.'))
  const { token, reviewerIds } = pending.continuation
  const body = offline || !retry ? { retry } : { retry, credentials: neededCredentials(
    pending.config.reviewers.filter(agent => reviewerIds.includes(agent.id)).map(agent => agent.provider), credentials) }
  return request<RunResult>(`/api/${offline ? 'demo/' : ''}runs/${encodeURIComponent(token)}/continue`, body)
}

// Demo discovery is artificial. Runs use the real local engine endpoint and
// never fall back to authored outcomes or the live-provider endpoint.
export function createApiClient(offline: boolean, getScenario: () => OfflineScenario = () => defaultOfflineScenario): ApiClient {
  const { request, endSession } = createRequester()
  const validateGovernance: ApiClient['validateGovernance'] = governancePolicy =>
    request('/api/governance/validate', { governancePolicy })
  if (offline) return {
    endSession,
    validateGovernance,
    health: async () => {
      const data = await request<Health>('/api/health')
      if (!data.engine?.available) throw new Error('The local governance engine is unavailable. Check the Python API installation.')
      return { ...data, providers: structuredClone(offlineProviders) }
    },
    models: async provider => {
      const scenario = getScenario()
      await delay()
      if (scenario.connectionError) throw new Error(scenario.connectionError)
      const models = offlineModels.filter(item => item.provider === provider)
      if (!models.length) throw new Error('Unsupported demo provider.')
      return { models: structuredClone(models) }
    },
    run: async config => {
      const scenario = getScenario()
      if (!matchesOfflineConfig(config, scenario.config)) {
        throw new Error('This setup does not match the demo inputs. Reload the scenario preset before running.')
      }
      if (scenario.requestError) throw new Error(scenario.requestError)
      return request<RunResult>('/api/demo/runs', { scenarioId: scenario.id, config })
    },
    continueRun: (pending, retry, credentials) => continueRun(request, true, pending, retry, credentials),
    rerunReviews: async () => { throw new Error('Reviewer reconfiguration is available for live runs only.') },
  }
  return {
    endSession,
    validateGovernance,
    health: () => request<Health>('/api/health'),
    models: async (provider, key) => {
      const connection = initialProviders.find(item => item.id === provider)!
      if (connection.keyRequired && !key.trim()) throw new Error(`Enter an API key for ${connection.name}.`)
      return request<{ models: Model[] }>('/api/models', { provider, key })
    },
    run: (config, credentials) => request<RunResult>('/api/runs', { config, credentials: neededCredentials(
      [...config.solutions, ...config.reviewers].map(agent => agent.provider), credentials) }),
    continueRun: (pending, retry, credentials) => continueRun(request, false, pending, retry, credentials),
    rerunReviews: (previous, reviewers, credentials) => {
      if (!previous.reviewRecovery) return Promise.reject(new Error('Saved answers are not available for another review.'))
      return request<RunResult>(`/api/runs/${encodeURIComponent(previous.reviewRecovery.token)}/reviews`, {
        reviewers, credentials: neededCredentials(reviewers.map(agent => agent.provider), credentials),
      })
    },
  }
}
