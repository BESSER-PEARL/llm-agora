import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApiClient, initialProviders } from './api'
import { defaultOfflineScenario, matchesOfflineConfig, offlineDelayMs, offlineEnabled, offlineModels, offlineScenarios } from './offline'
import { buildConfig } from './run'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const find = (id: string) => offlineScenarios.find(item => item.id === id)!

describe('authored offline fixtures', () => {
  it.each(offlineScenarios)('$id has matching identities, choices, counts and outcome', scenario => {
    const { config, result } = scenario
    // The same setup builder used by the UI reproduces each fixture exactly.
    const agents = (items: typeof config.solutions) => items.map(item => ({ id: item.id, modelId: `${item.provider}:${item.model}` }))
    expect(buildConfig(config.prompt, config.criteria, agents(config.solutions), agents(config.reviewers), offlineModels,
      { strategy: config.strategy, ratio: config.ratio ?? undefined, leaderId: config.leaderId ?? undefined })).toEqual(config)
    if (!result) { expect(scenario.requestError).toBeTruthy(); return }
    expect(result.config).toEqual(config)
    expect(result.solutions.map(({ id, provider, model }) => ({ id, provider, model }))).toEqual(config.solutions)
    for (const review of result.reviews) expect(config.reviewers).toContainEqual({ id: review.id, provider: review.provider, model: review.model })
    const ballot = result.decision
    if (!ballot) {
      expect(result.solutions.filter(item => item.status === 'completed')).toHaveLength(1)
      expect(result.reviews).toEqual([]); expect(result.winner).toBeNull()
      return
    }
    const successful = result.solutions.filter(item => item.status === 'completed').map(item => item.id)
    expect(Object.keys(ballot.counts)).toEqual(successful)
    const eligibleReviews = result.reviews.filter(item => ballot.eligible_reviewer_ids.includes(item.id))
    // Consistency checks only: the production transport never counts or selects.
    for (const candidate of successful) expect(ballot.counts[candidate]).toBe(eligibleReviews.filter(item => item.status === 'voted' && item.candidateId === candidate).length)
    expect(ballot.valid_vote_count).toBe(eligibleReviews.filter(item => item.status === 'voted').length)
    expect(ballot.abstained_reviewer_ids).toEqual(eligibleReviews.filter(item => item.status === 'abstained').map(item => item.id))
    expect(ballot.missing_reviewer_ids).toEqual(eligibleReviews.filter(item => ['invalid', 'failed'].includes(item.status)).map(item => item.id))
    for (const review of eligibleReviews.filter(item => item.status === 'voted')) expect(successful).toContain(review.candidateId)
    expect(result.winner?.id ?? null).toBe(ballot.winner_element_id)
    if (result.winner) expect(result.winner).toEqual(result.solutions.find(item => item.id === result.winner!.id))
    if (config.strategy === 'plurality') expect(ballot.minimum_participants).toBe(config.reviewers.length)
    if (config.strategy === 'leader_driven') expect(ballot.eligible_reviewer_ids).toEqual([config.leaderId])
  })

  it('keeps explicit policy boundary outcomes, eligibility and missing reviews', () => {
    expect(find('plurality').result!.decision!.counts.solution_2).toBe(2)
    expect(find('plurality').result!.decision!.valid_vote_count).toBe(5)
    expect(find('majority').result!.winner!.id).toBe('solution_2')
    expect(find('absolute-boundary').result!.winner).toBeNull()
    expect(find('majority-boundary').result!.reason).toBe('threshold_not_met')
    for (const id of ['unanimity', 'absolute-unanimity']) {
      expect(find(id).config.ratio).toBe(1); expect(find(id).result!.winner!.id).toBe('solution_2')
    }
    expect(find('leader').result!.decision!.valid_vote_count).toBe(1)
    expect(find('leader-missing').result!.winner).toBeNull()
    expect(find('tie').result!.reason).toBe('tie')
    expect(find('participation').result!.reason).toBe('insufficient_participation')
    expect(find('missing').result!.decision!.missing_reviewer_ids).toEqual(['reviewer_3', 'reviewer_4'])
    expect(find('missing').result!.decision!.abstained_reviewer_ids).toEqual(['reviewer_5'])
    expect(find('missing').result!.status).toBe('incomplete')
  })
})

describe('isolated frontend transport', () => {
  it('requires the exact explicit query opt-in', () => {
    for (const search of ['', '?offline=0', '?offline=true', '?demo=1']) expect(offlineEnabled(search)).toBe(false)
    expect(offlineEnabled('?offline=1')).toBe(true)
    expect(offlineEnabled('?other=x&offline=1')).toBe(true)
  })

  it('serves health, every provider, every scenario and errors with zero fetch calls', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn(() => { throw new Error('Network must never be used') })
    vi.stubGlobal('fetch', fetch)
    let scenario = defaultOfflineScenario
    const api = createApiClient(true, () => scenario)
    expect((await api.health()).providers.every(item => !item.keyRequired && item.name.includes('Demo'))).toBe(true)
    for (const { id } of initialProviders) {
      const pending = api.models(id, '')
      await vi.advanceTimersByTimeAsync(offlineDelayMs)
      expect((await pending).models.every(item => item.provider === id)).toBe(true)
    }
    for (scenario of offlineScenarios) {
      const pending = api.run(structuredClone(scenario.config), {})
      if (scenario.requestError) {
        const assertion = expect(pending).rejects.toThrow(scenario.requestError)
        await vi.advanceTimersByTimeAsync(offlineDelayMs); await assertion
      } else {
        await vi.advanceTimersByTimeAsync(offlineDelayMs)
        expect(await pending).toEqual(scenario.result)
      }
    }
    scenario = find('connection-error')
    const assertion = expect(api.models('openai', '')).rejects.toThrow('Simulated connection error')
    await vi.advanceTimersByTimeAsync(offlineDelayMs); await assertion
    await expect(api.run({ ...scenario.config, prompt: 'Unsupported prompt' }, {})).rejects.toThrow('Reload the scenario preset')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('rejects edits to every relevant setup field without a network fallback', async () => {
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
      await expect(api.run(config, {})).rejects.toThrow('authored demo fixture')
    }
    expect(fetch).not.toHaveBeenCalled()
  })

  it('simulates loading, captures the starting scenario, and returns fresh deterministic data', async () => {
    vi.useFakeTimers()
    let scenario = defaultOfflineScenario
    const api = createApiClient(true, () => scenario)
    let finished = false
    const pending = api.run(scenario.config, {}).then(result => { finished = true; return result })
    await vi.advanceTimersByTimeAsync(offlineDelayMs - 1); expect(finished).toBe(false)
    scenario = find('tie')
    await vi.advanceTimersByTimeAsync(1)
    const result = await pending
    expect(result).toEqual(defaultOfflineScenario.result)
    result.winner!.text = 'Mutated by caller'
    scenario = defaultOfflineScenario
    const second = api.run(scenario.config, {})
    await vi.advanceTimersByTimeAsync(offlineDelayMs)
    expect(await second).toEqual(defaultOfflineScenario.result)
  })

  it('preserves the live health, credentials, model discovery and run contract', async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sentinel: 'live' }) })
    vi.stubGlobal('fetch', fetch)
    const api = createApiClient(false)
    await api.health(); await api.models('openai', 'test-key'); await api.run(defaultOfflineScenario.config, { openai: 'test-key' })
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/health', '/api/models', '/api/runs'])
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ provider: 'openai', key: 'test-key' })
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ config: defaultOfflineScenario.config, credentials: { openai: 'test-key' } })
    fetch.mockResolvedValueOnce({ ok: false, json: async () => ({ detail: 'Provider unavailable' }) })
    await expect(api.health()).rejects.toThrow('Provider unavailable')
  })
})
