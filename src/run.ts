export type Provider = 'openai' | 'anthropic' | 'ollama' | 'litellm' | 'commandcode'
export type Model = { id: string; provider: Provider; model: string; name: string }
export type Agent = { id: string; modelId: string }
export type AgentConfig = { id: string; provider: Provider; model: string }
export type Strategy = 'plurality' | 'majority' | 'absolute_majority' | 'leader_driven' | 'imported'
export type Governance = { strategy: Strategy; ratio?: number; leaderId?: string; governancePolicy?: string }
export type RunConfig = { schemaVersion: '1.0'; prompt: string; criteria: string; solutions: AgentConfig[]; reviewers: AgentConfig[]; strategy: Strategy; ratio?: number | null; leaderId?: string | null; governancePolicy?: string }
export type ReviewAttempt = { number: number; format: 'json_schema' | 'prompt_json'; status: 'voted' | 'abstained' | 'invalid' | 'failed'; cleanup?: 'none' | 'markdown_fence'; validationError?: string; failureKind?: 'refusal' | 'provider'; outputLength?: number; outputSha256?: string }
export type Output = { id: string; provider: Provider; model: string; status: string; text?: string; error?: string; candidateId?: string | null; rationale?: string; attempts?: ReviewAttempt[] }
export type ReviewContinuation = { token: string; reviewerIds: string[] }
export type RunResult = { id: string; config: RunConfig; status: string; reason: string; solutions: Output[]; reviews: Output[]; winner: Output | null; continuation?: ReviewContinuation; reviewRecovery?: { token: string }; reviewRound?: number; partialDecision?: { status: "selected" | "no_decision"; reason: string; winner: Output | null; counts: Record<string, number>; validVoteCount: number; missingReviewerIds: string[]; abstainedReviewerIds: string[] }; execution?: { mode: 'demo'; scenarioId: string; engineVersion: string | null }; decision: { policy_id?: string; status: string; reason: string; counts: Record<string, number>; eligible_reviewer_ids: string[]; valid_vote_count: number; minimum_participants: number; winner_element_id: string | null; missing_reviewer_ids: string[]; abstained_reviewer_ids: string[]; closure_reason: string | null } | null }

export function resizeAgents(agents: Agent[], count: number, kind: 'solution' | 'reviewer', models: Model[]): Agent[] {
  return Array.from({ length: count }, (_, index) => agents[index] ?? {
    id: `${kind}_${index + 1}`, modelId: models[index % Math.max(models.length, 1)]?.id ?? '',
  })
}

export function buildReviewers(agents: Agent[], models: Model[], config: RunConfig): AgentConfig[] {
  if (!agents.length) throw new Error('Choose at least one reviewer.')
  const reviewers = agents.map(agent => {
    const model = models.find(item => item.id === agent.modelId)
    if (!model) throw new Error('Choose a connected model for every reviewer.')
    return { id: agent.id, provider: model.provider, model: model.model }
  })
  if (config.strategy === 'leader_driven' && !reviewers.some(agent => agent.id === config.leaderId)) {
    throw new Error('Keep the designated leader in the reviewer panel.')
  }
  return reviewers
}

export function buildConfig(prompt: string, criteria: string, solutions: Agent[], reviewers: Agent[], models: Model[], governance: Governance = { strategy: 'plurality' }): RunConfig {
  if (!prompt.trim()) throw new Error('Enter a prompt.')
  const resolve = (agents: Agent[]) => agents.map((agent) => {
    const model = models.find((item) => item.id === agent.modelId)
    if (!model) throw new Error('Choose a connected model for every agent.')
    return { id: agent.id, provider: model.provider, model: model.model }
  })
  const policy: Governance = { strategy: governance.strategy }
  if (governance.strategy === 'majority' || governance.strategy === 'absolute_majority') {
    const ratio = governance.ratio ?? 0.5
    if (!Number.isFinite(ratio) || ratio < 0 || ratio > 1) throw new Error('Enter a threshold from 0 to 100%.')
    policy.ratio = ratio
  }
  if (governance.strategy === 'leader_driven') {
    if (!reviewers.some(agent => agent.id === governance.leaderId)) throw new Error('Select an eligible reviewer as leader.')
    policy.leaderId = governance.leaderId
  }
  if (governance.strategy === 'imported') {
    if (!governance.governancePolicy?.trim()) throw new Error('Choose a governance file.')
    policy.governancePolicy = governance.governancePolicy
  }
  return { schemaVersion: '1.0', prompt: prompt.trim(), criteria: criteria.trim(),
    solutions: resolve(solutions), reviewers: resolve(reviewers), ...policy }
}
