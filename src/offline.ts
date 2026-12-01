import fixtures from '../fixtures/demo/scenarios.json'
import type { Model, RunConfig } from './run'

// Shared artificial inputs only. Outcomes are calculated by the Python engine.
export type OfflineScenario = {
  id: string; label: string; description: string; config: RunConfig
  connectionError?: string; requestError?: string
}
export const offlineDelayMs = 450
export const offlineScenarios: OfflineScenario[] = fixtures.map(({ id, label, description, config, connectionError, requestError }) => ({
  id, label, description, config: config as RunConfig, connectionError, requestError,
}))
export const offlineModels: Model[] = (['openai', 'anthropic', 'ollama', 'litellm', 'commandcode'] as const).flatMap(provider =>
  [...Array.from({ length: 4 }, (_, i) => `demo-solution-${i + 1}`),
    ...Array.from({ length: 5 }, (_, i) => `demo-reviewer-${i + 1}`)].map(model => ({
    id: `${provider}:${model}`, provider, model, name: `Demo ${model.replace('demo-', '').replace('-', ' ')}`,
  })))
export const defaultOfflineScenario = offlineScenarios[0]
export const offlineEnabled = (search: string) => new URLSearchParams(search).get('offline') === '1'

// A preset describes fixed synthetic responses, so edited inputs must not be
// paired with responses authored for a different setup.
export function matchesOfflineConfig(actual: RunConfig, expected: RunConfig): boolean {
  const normalize = (value: RunConfig) => JSON.stringify([
    value.schemaVersion, value.prompt, value.criteria, value.strategy, value.ratio ?? null, value.leaderId ?? null,
    value.solutions.map(item => [item.id, item.provider, item.model]),
    value.reviewers.map(item => [item.id, item.provider, item.model]),
  ])
  return normalize(actual) === normalize(expected)
}
