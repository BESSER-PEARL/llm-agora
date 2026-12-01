import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApiClient, initialProviders } from './api'
import { defaultOfflineScenario, matchesOfflineConfig, offlineDelayMs, offlineEnabled, offlineModels, offlineScenarios } from './offline'
import { buildConfig } from './run'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const find = (id: string) => offlineScenarios.find(item => item.id === id)!
const backendResult = () => ({ id: 'actual-backend-run', config: defaultOfflineScenario.config,
  status: 'no_decision', reason: 'engine-test-marker', solutions: [], reviews: [], winner: null, decision: null,
  execution: { mode: 'demo', scenarioId: 'plurality', engineVersion: 'test-engine' } })

describe('artificial demo inputs', () => {
  it.each(offlineScenarios)('$id has a setup matching the UI and no authored outcome', scenario => {
    const { config } = scenario
    const agents = (items: typeof config.solutions) => items.map(item => ({ id: item.id, modelId: `${item.provider}:${item.model}` }))
    expect(buildConfig(config.prompt, config.criteria, agents(config.solutions), agents(config.reviewers), offlineModels,
      { strategy: config.strategy, ratio: config.ratio ?? undefined, leaderId: config.leaderId ?? undefined })).toEqual(config)
    expect(scenario).not.toHaveProperty('result')
    expect(scenario).not.toHaveProperty('decision')
    expect(scenario).not.toHaveProperty('winner')
  })

  it('requires the exact explicit query opt-in', () => {
    for (const search of ['', '?offline=0', '?offline=true', '?demo=1']) expect(offlineEnabled(search)).toBe(false)
    expect(offlineEnabled('?offline=1')).toBe(true)
    expect(offlineEnabled('?other=x&offline=1')).toBe(true)
  })
})

describe('engine-backed demo transport', () => {
  it('checks the real API and engine while keeping demo connections credential-free', async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ providers: initialProviders,
      engine: { available: true, version: '1.1.0.dev1' } }) })
    vi.stubGlobal('fetch', fetch)
    const health = await createApiClient(true).health()
    expect(fetch.mock.calls[0][0]).toBe('/api/health')
    expect(health.engine?.available).toBe(true)
    expect(health.providers.every(item => !item.keyRequired && item.name.includes('Demo'))).toBe(true)
    fetch.mockResolvedValueOnce({ ok: true, json: async () => ({ providers: initialProviders, engine: { available: false, version: null } }) })
    await expect(createApiClient(true).health()).rejects.toThrow('governance engine is unavailable')
  })

  it('sends every runnable scenario to the engine endpoint with no credentials or expected decision', async () => {
    const reply = backendResult()
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => reply })
    vi.stubGlobal('fetch', fetch)
    let scenario = defaultOfflineScenario
    const api = createApiClient(true, () => scenario)
    for (scenario of offlineScenarios.filter(item => !item.requestError)) {
      expect(await api.run(structuredClone(scenario.config), { openai: 'never-send-this-key' })).toBe(reply)
      const [path, options] = fetch.mock.calls.at(-1)!
      expect(path).toBe('/api/demo/runs')
      expect(JSON.parse(options.body)).toEqual({ scenarioId: scenario.id, config: scenario.config })
      expect(options.body).not.toContain('never-send-this-key')
    }
    expect(fetch).toHaveBeenCalledTimes(16)
  })

  it('uses artificial model discovery and explicitly simulated communication errors without provider requests', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn(); vi.stubGlobal('fetch', fetch)
    let scenario = defaultOfflineScenario
    const api = createApiClient(true, () => scenario)
    for (const { id } of initialProviders) {
      const pending = api.models(id, 'unused-key')
      await vi.advanceTimersByTimeAsync(offlineDelayMs)
      expect((await pending).models.every(item => item.provider === id)).toBe(true)
    }
    scenario = find('connection-error')
    const assertion = expect(api.models('openai', '')).rejects.toThrow('Simulated connection error')
    await vi.advanceTimersByTimeAsync(offlineDelayMs); await assertion
    for (scenario of offlineScenarios.filter(item => item.requestError)) {
      await expect(api.run(scenario.config, {})).rejects.toThrow(scenario.requestError)
    }
    expect(fetch).not.toHaveBeenCalled()
  })

  it('rejects edits to every relevant setup field before calling the backend', async () => {
    const fetch = vi.fn(); vi.stubGlobal('fetch', fetch)
    const api = createApiClient(true)
    const original = defaultOfflineScenario.config
    const changed = [
      { ...original, prompt: 'Changed' }, { ...original, criteria: 'Changed' },
      { ...original, strategy: 'majority' as const }, { ...original, ratio: 0.5 }, { ...original, leaderId: 'reviewer_2' },
      { ...original, solutions: original.solutions.slice(0, 2) }, { ...original, reviewers: original.reviewers.slice(0, 2) },
      { ...original, solutions: original.solutions.map((item, i) => i ? item : { ...item, provider: 'anthropic' as const }) },
      { ...original, reviewers: original.reviewers.map((item, i) => i ? item : { ...item, model: 'other-model' }) },
    ]
    for (const config of changed) {
      expect(matchesOfflineConfig(config, original)).toBe(false)
      await expect(api.run(config, {})).rejects.toThrow('Reload the scenario preset')
    }
    expect(fetch).not.toHaveBeenCalled()
  })

  it('waits for the actual engine response and retains the submitted scenario', async () => {
    let resolve!: (value: unknown) => void
    const fetch = vi.fn((path: string, _options?: RequestInit) => path === '/api/session'
      ? Promise.resolve({ ok: true, json: async () => ({ csrfToken: 'artificial-csrf' }) })
      : new Promise(done => { resolve = done }))
    vi.stubGlobal('fetch', fetch)
    let scenario = defaultOfflineScenario
    const api = createApiClient(true, () => scenario)
    let finished = false
    const pending = api.run(scenario.config, {}).then(result => { finished = true; return result })
    await vi.waitFor(() => expect(resolve).toBeTypeOf('function'))
    expect(finished).toBe(false)
    scenario = find('tie')
    const reply = backendResult()
    resolve({ ok: true, json: async () => reply })
    expect(await pending).toBe(reply)
    expect(JSON.parse(fetch.mock.calls[1][1]!.body as string).scenarioId).toBe('plurality')
  })

  it('surfaces API and engine failures without an authored-result or live-provider fallback', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ csrfToken: 'artificial-csrf' }) })
      .mockResolvedValueOnce({ ok: false, status: 503, json: async () => ({ detail: 'The decision engine could not evaluate this demo run' }) })
      .mockRejectedValueOnce(new TypeError('Connection refused'))
    vi.stubGlobal('fetch', fetch)
    const api = createApiClient(true)
    await expect(api.run(defaultOfflineScenario.config, {})).rejects.toThrow('decision engine could not evaluate')
    await expect(api.run(defaultOfflineScenario.config, {})).rejects.toThrow('API is unavailable')
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/session', '/api/demo/runs', '/api/demo/runs'])
  })

  it('uses the live API for health, key validation, and runs', async () => {
    const fetch = vi.fn().mockImplementation(async path => ({ ok: true, json: async () =>
      path === '/api/session' ? { csrfToken: 'artificial-csrf' } : { sentinel: 'live' } }))
    vi.stubGlobal('fetch', fetch)
    const api = createApiClient(false)
    await api.health(); await api.models('openai', 'test-key'); await api.run(defaultOfflineScenario.config, { openai: 'test-key' })
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/health', '/api/session', '/api/models', '/api/runs'])
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ provider: 'openai', key: 'test-key' })
    expect(JSON.parse(fetch.mock.calls[3][1].body)).toEqual({ config: defaultOfflineScenario.config, credentials: { openai: 'test-key' } })
    fetch.mockResolvedValueOnce({ ok: false, json: async () => ({ detail: 'Provider unavailable' }) })
    await expect(api.health()).rejects.toThrow('Provider unavailable')
  })
})
