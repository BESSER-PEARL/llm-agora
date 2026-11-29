import { describe, expect, it } from 'vitest'
import { buildConfig, buildReviewers, resizeAgents, type Model } from './run'
const models: Model[] = [{ id: 'ollama:one', provider: 'ollama', model: 'one', name: 'One' },
  { id: 'openai:two', provider: 'openai', model: 'two', name: 'Two' }]

describe('run configuration', () => {
  it('builds a replacement review panel even when the original solution provider is disconnected', () => {
    const original = buildConfig('Question', '', resizeAgents([], 2, 'solution', models),
      resizeAgents([], 3, 'reviewer', models), models)
    const remaining = [models[0]]
    const replacements = buildReviewers(resizeAgents([], 2, 'reviewer', remaining), remaining, original)
    expect(replacements).toEqual([
      { id: 'reviewer_1', provider: 'ollama', model: 'one' },
      { id: 'reviewer_2', provider: 'ollama', model: 'one' },
    ])
    expect(original.solutions[1].provider).toBe('openai')
  })

  it('rejects missing reviewer models and removal of the original leader', () => {
    const original = buildConfig('Question', '', resizeAgents([], 2, 'solution', models),
      resizeAgents([], 3, 'reviewer', models), models, { strategy: 'leader_driven', leaderId: 'reviewer_3' })
    expect(() => buildReviewers(resizeAgents([], 3, 'reviewer', models), [], original)).toThrow('connected model')
    expect(() => buildReviewers(resizeAgents([], 2, 'reviewer', models), models, original)).toThrow('designated leader')
  })
  it('preserves existing assignments when the agent count changes', () => {
    const agents = resizeAgents([], 2, 'solution', models)
    agents[0].modelId = models[1].id
    const resized = resizeAgents(agents, 9, 'solution', models)
    expect(resized.slice(0, 2)).toEqual(agents)
    expect(new Set(resized.map((agent) => agent.id)).size).toBe(9)
  })
  it('builds nine solutions and reviewers with the ninth reviewer as leader', () => {
    const config = buildConfig('Question', '', resizeAgents([], 9, 'solution', models),
      resizeAgents([], 9, 'reviewer', models), models, { strategy: 'leader_driven', leaderId: 'reviewer_9' })
    expect(config.solutions).toHaveLength(9)
    expect(config.reviewers).toHaveLength(9)
    expect(config.solutions[8].id).toBe('solution_9')
    expect(config.leaderId).toBe('reviewer_9')
  })
  it('sends the selected provider/model and excludes connection credentials', () => {
    const config = buildConfig(' Question ', '', resizeAgents([], 2, 'solution', models),
      resizeAgents([], 1, 'reviewer', models), models)
    expect(config.prompt).toBe('Question')
    expect(config.solutions[1]).toEqual({ id: 'solution_2', provider: 'openai', model: 'two' })
    expect(config).not.toHaveProperty('credentials')
  })
  it('rejects empty prompts and models removed by disconnecting', () => {
    const solutions = resizeAgents([], 2, 'solution', models)
    const reviewers = resizeAgents([], 1, 'reviewer', models)
    expect(() => buildConfig('  ', '', solutions, reviewers, models)).toThrow('prompt')
    expect(() => buildConfig('Question', '', solutions, reviewers, [])).toThrow('connected model')
  })
})

it('omits irrelevant controls when switching governance policies', () => {
  const solutions = resizeAgents([], 2, 'solution', models)
  const reviewers = resizeAgents([], 2, 'reviewer', models)
  const config = (strategy: 'plurality' | 'majority' | 'absolute_majority' | 'leader_driven') =>
    buildConfig('Question', '', solutions, reviewers, models, { strategy, ratio: 0.7, leaderId: 'reviewer_2' })
  expect(config('plurality')).not.toHaveProperty('ratio')
  expect(config('plurality')).not.toHaveProperty('leaderId')
  expect(config('majority').ratio).toBe(0.7)
  expect(config('absolute_majority')).not.toHaveProperty('leaderId')
  expect(config('leader_driven').leaderId).toBe('reviewer_2')
  expect(config('leader_driven')).not.toHaveProperty('ratio')
  expect(() => buildConfig('Q','',solutions,reviewers,models,{strategy:'majority',ratio:NaN})).toThrow('threshold')
  expect(() => buildConfig('Q','',solutions,reviewers,models,{strategy:'leader_driven',leaderId:'reviewer_5'})).toThrow('leader')
})
