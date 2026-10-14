import type { Model, Provider, RunConfig, RunResult } from './run'
import { defaultOfflineScenario, matchesOfflineConfig, offlineDelayMs, offlineModels, type OfflineScenario } from './offline'

export type Connection = { id: Provider; name: string; keyRequired: boolean }
export const initialProviders: Connection[] = [
  { id: 'openai', name: 'OpenAI', keyRequired: true },
  { id: 'anthropic', name: 'Anthropic', keyRequired: true },
  { id: 'ollama', name: 'Ollama (local)', keyRequired: false },
  { id: 'litellm', name: 'LiteLLM', keyRequired: false },
]
export const offlineProviders = initialProviders.map(item => ({ ...item, name: `${item.name} · Demo`, keyRequired: false }))
type Health = { providers: Connection[] }
export type ApiClient = {
  health: () => Promise<Health>
  models: (provider: Provider, key: string) => Promise<{ models: Model[] }>
  run: (config: RunConfig, credentials: Partial<Record<Provider, string>>) => Promise<RunResult>
}
async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? undefined : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) throw new Error(data?.detail ?? 'The local API is unavailable.')
  return data
}
const delay = () => new Promise<void>(resolve => setTimeout(resolve, offlineDelayMs))

// Choose the complete transport once at mount. Offline methods have no fetch or
// fallback path, including errors and unsupported setups.
export function createApiClient(offline: boolean, getScenario: () => OfflineScenario = () => defaultOfflineScenario): ApiClient {
  if (offline) return {
    health: async () => ({ providers: structuredClone(offlineProviders) }),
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
        throw new Error('This setup does not match the authored demo fixture. Reload the scenario preset before running.')
      }
      await delay()
      if (scenario.requestError) throw new Error(scenario.requestError)
      if (!scenario.result) throw new Error('No authored result exists for this demo scenario.')
      return structuredClone(scenario.result)
    },
  }
  return {
    health: () => request<Health>('/api/health'),
    models: (provider, key) => request<{ models: Model[] }>('/api/models', { provider, key }),
    run: (config, credentials) => request<RunResult>('/api/runs', { config, credentials }),
  }
}
