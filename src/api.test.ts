import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApiClient } from './api'
import { defaultOfflineScenario, offlineScenarios } from './offline'
import type { RunResult } from './run'
import { catalogModels, hasModelCatalog } from './modelCatalog'

afterEach(() => vi.unstubAllGlobals())

const pendingRun = (): RunResult => ({
  id: 'original-run', config: { ...structuredClone(defaultOfflineScenario.config), reviewers: [
    { id: 'reviewer_1', provider: 'openai', model: 'original-model' },
    { id: 'reviewer_2', provider: 'anthropic', model: 'valid-model' },
    { id: 'reviewer_3', provider: 'ollama', model: 'local-model' },
  ] }, status: 'awaiting_review_confirmation', reason: 'invalid_reviews',
  continuation: { token: 'opaque-token', reviewerIds: ['reviewer_1', 'reviewer_3'] },
  solutions: [], reviews: [], decision: null, winner: null,
})

function mockResponse(reply: unknown) {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => reply })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('provider connections', () => {
  it('requires server validation for Command Code setup', () => {
    expect(hasModelCatalog('commandcode')).toBe(false)
    expect(catalogModels('commandcode')).toBeNull()
  })

  it.each(['openai', 'anthropic', 'commandcode'] as const)('rejects %s setup when server authentication fails', async provider => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, json: async () => ({ detail: 'Command Code (HTTP 401): Authentication failed; check the API key.' }) }))
    await expect(createApiClient(false).models(provider, 'artificial-invalid-key')).rejects.toThrow('Authentication failed')
  })

  it('forwards the saved Command Code key for assigned agents', async () => {
    const fetch = mockResponse({})
    const config = pendingRun().config
    config.solutions = config.solutions.map(agent => ({ ...agent, provider: 'commandcode', model: 'claude-test' }))
    config.reviewers = [{ id: 'reviewer_1', provider: 'commandcode', model: 'claude-test' }]
    await createApiClient(false).run(config, { commandcode: 'artificial-command-key', openai: 'unused-key' })
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ config, credentials: { commandcode: 'artificial-command-key' } })
  })
  it.each([['openai', 10], ['anthropic', 12]] as const)('loads the %s catalog only through server validation', async (provider, count) => {
    const fetch = mockResponse({ models: catalogModels(provider) })
    const api = createApiClient(false)
    const result = await api.models(provider, 'artificial-key')
    expect(result.models).toEqual(catalogModels(provider))
    expect(result.models).toHaveLength(count)
    expect(result.models.every(model => model.provider === provider)).toBe(true)
    expect(JSON.stringify(result)).not.toContain('artificial-key')
    expect(result.models.some(model => model.model === 'gpt-4')).toBe(false)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ provider, key: 'artificial-key' })
    await api.models(provider, 'replacement')
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ provider, key: 'replacement' })
  })

  it.each([['openai', 'OpenAI'], ['anthropic', 'Anthropic'], ['commandcode', 'Command Code']] as const)('rejects blank %s keys without a request', async (provider, name) => {
    const fetch = mockResponse({})
    await expect(createApiClient(false).models(provider, '   ')).rejects.toThrow(`Enter an API key for ${name}.`)
    expect(fetch).not.toHaveBeenCalled()
  })

  it.each(['ollama', 'litellm', 'commandcode'] as const)('retains %s discovery using its entered key', async provider => {
    const fetch = mockResponse({ models: [] })
    await createApiClient(false).models(provider, 'artificial-provider-key')
    expect(fetch.mock.calls.map(call => [call[0], JSON.parse(call[1].body)])).toEqual([
      ['/api/models', { provider, key: 'artificial-provider-key' }],
    ])
  })

  it.each(['openai', 'anthropic', 'commandcode'] as const)('keeps offline %s discovery on demo fixtures without the live catalog', async provider => {
    const fetch = mockResponse({})
    const result = await createApiClient(true).models(provider, '')
    expect(result.models.every(model => model.model.startsWith('demo-'))).toBe(true)
    expect(result.models.length).toBeGreaterThan(0)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('sends both assigned provider keys and excludes an unused connection', async () => {
    const fetch = mockResponse({})
    const config = pendingRun().config
    await createApiClient(false).run(config, {
      openai: 'artificial-openai', anthropic: 'artificial-anthropic', litellm: 'unused',
    })
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ config, credentials: {
      openai: 'artificial-openai', anthropic: 'artificial-anthropic',
    } })
  })
})

describe('reviewer confirmation transport', () => {
  it('reruns only reviewers with their keys and no client-supplied answers', async () => {
    const previous = { ...pendingRun(), reviewRecovery: { token: 'saved/answers' } }
    const fetch = mockResponse({})
    const reviewers = [{ id: 'reviewer_1', provider: 'commandcode' as const, model: 'replacement' }]
    await createApiClient(false).rerunReviews(previous, reviewers, { commandcode: 'needed', openai: 'solution-key' })
    expect(fetch.mock.calls[0][0]).toBe('/api/runs/saved%2Fanswers/reviews')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ reviewers, credentials: { commandcode: 'needed' } })
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('does not start a new full run when recovery is unavailable or rejected', async () => {
    const fetch = mockResponse({})
    const api = createApiClient(false)
    await expect(api.rerunReviews(pendingRun(), [], {})).rejects.toThrow('not available')
    expect(fetch).not.toHaveBeenCalled()
    fetch.mockResolvedValueOnce({ ok: false, json: async () => ({ detail: 'Saved answers expired' }) })
    await expect(api.rerunReviews({ ...pendingRun(), reviewRecovery: { token: 'expired' } }, [], {})).rejects.toThrow('expired')
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/runs/expired/reviews'])
  })
  it('returns the first-round result without automatically issuing a recovery request', async () => {
    const pending = pendingRun()
    const fetch = mockResponse(pending)
    const result = await createApiClient(false).run(pending.config, { openai: 'needed', litellm: 'unused' })
    expect(result).toBe(pending)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(JSON.parse(fetch.mock.calls[0][1].body).credentials).toEqual({ openai: 'needed' })
  })

  it('resends only affected provider keys, with no client votes, winner, or original inputs', async () => {
    const pending = pendingRun()
    const finished = { ...pending, continuation: undefined, status: 'selected' }
    const fetch = mockResponse(finished)
    expect(await createApiClient(false).continueRun(pending, true,
      { openai: 'retry-key', anthropic: 'keep-in-memory', litellm: 'also-unused' })).toBe(finished)
    expect(fetch.mock.calls[0][0]).toBe('/api/runs/opaque-token/continue')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ retry: true, credentials: { openai: 'retry-key' } })
  })

  it('declines without sending any credentials', async () => {
    const fetch = mockResponse({})
    await createApiClient(false).continueRun(pendingRun(), false, { openai: 'never-send' })
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ retry: false })
  })

  it.each([true, false])('continues demo retry=%s without credentials or a new scenario selection', async retry => {
    const pending = pendingRun()
    const fetch = mockResponse({})
    const api = createApiClient(true, () => offlineScenarios.find(item => item.id === 'tie')!)
    await api.continueRun(pending, retry, { openai: 'never-send' })
    expect(fetch.mock.calls[0][0]).toBe('/api/demo/runs/opaque-token/continue')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ retry })
  })

  it('requires a pending continuation and surfaces expired decisions without another request', async () => {
    const fetch = mockResponse({ detail: 'This reviewer decision has expired or was already used' })
    fetch.mockResolvedValue({ ok: false, json: async () => ({ detail: 'This reviewer decision has expired or was already used' }) })
    const api = createApiClient(false)
    await expect(api.continueRun({ ...pendingRun(), continuation: undefined }, true, {})).rejects.toThrow('no pending reviewer decision')
    expect(fetch).not.toHaveBeenCalled()
    await expect(api.continueRun(pendingRun(), true, {})).rejects.toThrow('expired')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})
