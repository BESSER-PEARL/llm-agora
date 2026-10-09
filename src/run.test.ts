import { describe, expect, it } from 'vitest'
import { buildConfig, resizeAgents, type Model } from './run'
const models: Model[] = [{ id: 'ollama:one', provider: 'ollama', model: 'one', name: 'One' },
  { id: 'openai:two', provider: 'openai', model: 'two', name: 'Two' }]

describe('run configuration', () => {
  it('preserves existing assignments when the agent count changes', () => {
    const agents = resizeAgents([], 2, 'solution', models)
    agents[0].modelId = models[1].id
    const resized = resizeAgents(agents, 5, 'solution', models)
    expect(resized.slice(0, 2)).toEqual(agents)
    expect(new Set(resized.map((agent) => agent.id)).size).toBe(5)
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
