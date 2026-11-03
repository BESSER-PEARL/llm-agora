import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApiClient } from './api'
import { defaultOfflineScenario, offlineScenarios } from './offline'
import type { RunResult } from './run'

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
  it('discovers each provider using the key entered for that provider', async () => {
    const fetch = mockResponse({ models: [] })
    const api = createApiClient(false)
    await api.models('openai', 'artificial-openai')
    await api.models('anthropic', 'artificial-anthropic')
    expect(fetch.mock.calls.map(call => [call[0], JSON.parse(call[1].body)])).toEqual([
      ['/api/models', { provider: 'openai', key: 'artificial-openai' }],
      ['/api/models', { provider: 'anthropic', key: 'artificial-anthropic' }],
    ])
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
