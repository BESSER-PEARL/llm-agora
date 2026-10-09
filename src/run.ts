export type Provider = 'openai' | 'anthropic' | 'ollama' | 'litellm'
export type Model = { id: string; provider: Provider; model: string; name: string }
export type Agent = { id: string; modelId: string }
export type AgentConfig = { id: string; provider: Provider; model: string }
export type RunConfig = { schemaVersion: '1.0'; prompt: string; criteria: string; solutions: AgentConfig[]; reviewers: AgentConfig[]; strategy: 'plurality' }
export type Output = { id: string; provider: Provider; model: string; status: string; text?: string; error?: string; candidateId?: string | null; rationale?: string }
export type RunResult = { id: string; config: RunConfig; status: string; reason: string; solutions: Output[]; reviews: Output[]; winner: Output | null; decision: { status: string; reason: string; counts: Record<string, number>; valid_vote_count: number; minimum_participants: number; winner_element_id: string | null; missing_reviewer_ids: string[]; abstained_reviewer_ids: string[]; closure_reason: string | null } | null }

export function resizeAgents(agents: Agent[], count: number, kind: 'solution' | 'reviewer', models: Model[]): Agent[] {
  return Array.from({ length: count }, (_, index) => agents[index] ?? {
    id: `${kind}_${index + 1}`, modelId: models[index % Math.max(models.length, 1)]?.id ?? '',
  })
}

export function buildConfig(prompt: string, criteria: string, solutions: Agent[], reviewers: Agent[], models: Model[]): RunConfig {
  if (!prompt.trim()) throw new Error('Enter a prompt.')
  const resolve = (agents: Agent[]) => agents.map((agent) => {
    const model = models.find((item) => item.id === agent.modelId)
    if (!model) throw new Error('Choose a connected model for every agent.')
    return { id: agent.id, provider: model.provider, model: model.model }
  })
  return { schemaVersion: '1.0', prompt: prompt.trim(), criteria: criteria.trim(),
    solutions: resolve(solutions), reviewers: resolve(reviewers), strategy: 'plurality' }
}
