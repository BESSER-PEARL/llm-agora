export type TemplateId = 'panel' | 'review' | 'consensus'
export type Procedure = 'MajorityPolicy' | 'AbsoluteMajorityPolicy' | 'ConsensusPolicy'
export type ScenarioId = 'support' | 'reject' | 'split' | 'missing' | 'risk'
export type RunStatus = 'accepted' | 'rejected' | 'abstained' | 'human_review'
export type EngineDecision = 'accepted' | 'rejected' | 'undecided'

export interface LayerConfig {
  id: string
  agentCount: number
  procedure: Procedure
}

export interface RunConfig {
  schemaVersion: '0.1.0'
  templateId: TemplateId
  layers: LayerConfig[]
}

export interface WorkflowLayer {
  id: string
  policyId: string
  label: string
  role: string
  agentIds: string[]
  visibility: string
  execution: 'parallel' | 'sequential'
}

export interface WorkflowSpec {
  schemaVersion: '0.1.0'
  templateId: TemplateId
  candidateId: 'candidate_001'
  scopeId: 'deliberation_demo'
  layers: WorkflowLayer[]
}

export interface TraceEvent {
  sequence: number
  type: 'phase_open' | 'agent_output' | 'invalid_output' | 'abstention' | 'alternative' | 'phase_close' | 'run_disposition'
  layerId?: string
  policyId?: string
  participantId?: string
  title: string
  detail: string
  vote?: 'approve' | 'reject' | 'none'
  sourceIds?: string[]
  visibility?: string
}

export interface PhaseResult {
  layerId: string
  policyId: string
  label: string
  procedure: Procedure
  eligible: number
  valid: number
  approvals: number
  rejections: number
  missing: number
  invalidOutputs: number
  abstentions: number
  threshold: string
  decision: EngineDecision
  dissentIds: string[]
}

export interface Simulation {
  scenarioId: ScenarioId
  scenarioLabel: string
  candidate: string
  events: TraceEvent[]
  alternatives: { id: string; proposedBy: string; description: string; status: 'not_advanced' }[]
  phases: PhaseResult[]
  engineDecision: EngineDecision
  runStatus: RunStatus
  reasonCodes: string[]
  explanation: string
  fixtureVersion: '0.1.0'
}
