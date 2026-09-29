import { compileConfig, participantId, policyId } from './compiler'
import { layerRole, procedureLabel } from './templates'
import type {
  EngineDecision,
  EngineAudit,
  PhaseResult,
  RunConfig,
  RunStatus,
  ScenarioId,
  Simulation,
  TraceEvent,
} from './types'

interface ScenarioInfo {
  id: ScenarioId
  label: string
  subtitle: string
  candidate: string
  sourceIds: string[]
}

export const scenarios: ScenarioInfo[] = [
  {
    id: 'support',
    label: 'Supported claim',
    subtitle: 'Consistent findings and complete participation',
    candidate: 'Approve this synthetic research summary for the internal methods brief.',
    sourceIds: ['SYN-01', 'SYN-02'],
  },
  {
    id: 'reject',
    label: 'Unsupported claim',
    subtitle: 'Most agents identify unsupported assertions',
    candidate: 'Approve this synthetic research summary for the internal methods brief.',
    sourceIds: ['SYN-01'],
  },
  {
    id: 'split',
    label: 'Material disagreement',
    subtitle: 'Reasoned objections remain after review',
    candidate: 'Approve this synthetic research summary for the internal methods brief.',
    sourceIds: ['SYN-01', 'SYN-03'],
  },
  {
    id: 'missing',
    label: 'Evidence gap',
    subtitle: 'Outputs fail validation or abstain',
    candidate: 'Approve this synthetic research summary for the internal methods brief.',
    sourceIds: [],
  },
  {
    id: 'risk',
    label: 'Health risk signal',
    subtitle: 'Synthetic medication interaction requires a human',
    candidate: 'Release a synthetic supplement evidence brief for human research review.',
    sourceIds: ['SYN-H1', 'SYN-H2'],
  },
]

export const syntheticSources: Record<string, string> = {
  'SYN-01': 'Synthetic research abstract used as the initial source record.',
  'SYN-02': 'Synthetic independent verification note supporting the summary.',
  'SYN-03': 'Synthetic conflicting interpretation retained as dissent.',
  'SYN-H1': 'Synthetic supplement evidence brief; no real health data.',
  'SYN-H2': 'Synthetic medication interaction warning requiring human assessment.',
}

function getScenario(id: ScenarioId): ScenarioInfo {
  return scenarios.find((scenario) => scenario.id === id)!
}

function voteFor(scenarioId: ScenarioId, agentIndex: number, agentCount: number): 'approve' | 'reject' | 'none' {
  switch (scenarioId) {
    case 'support':
    case 'risk':
      return 'approve'
    case 'reject':
      return agentIndex === agentCount - 1 && agentCount > 2 ? 'approve' : 'reject'
    case 'split':
      return agentIndex % 2 === 0 && agentCount > 1 ? 'approve' : 'reject'
    case 'missing':
      return 'none'
  }
}

function sourceIdsFor(scenarioId: ScenarioId, vote: 'approve' | 'reject'): string[] {
  if (scenarioId === 'risk') return ['SYN-H1', 'SYN-H2']
  if (scenarioId === 'split') return vote === 'approve' ? ['SYN-01'] : ['SYN-03']
  if (scenarioId === 'support') return ['SYN-01', 'SYN-02']
  return ['SYN-01']
}

function outputDetail(role: string, scenarioId: ScenarioId, vote: 'approve' | 'reject', agentIndex: number): string {
  if (scenarioId === 'risk') return 'Supports the research summary as a draft, while flagging a possible medication interaction for human assessment.'
  const position = vote === 'approve'
    ? (agentIndex % 2 === 0 ? 'Finds the claim traceable to the cited synthetic record.' : 'Finds the summary internally consistent with the synthetic verification note.')
    : (scenarioId === 'split' ? 'Disputes the interpretation of a conflicting synthetic record.' : 'Identifies an unsupported assertion in the candidate summary.')
  if (role === 'Solvers') return `Independent solver: ${position}`
  if (role === 'Blinded reviewers') return `Blinded review of anonymized findings: ${position}`
  if (role === 'Evidence verifiers') return `Source provenance check: ${position}`
  if (role === 'Approval gate') return `Release gate assessment: ${position}`
  if (role.startsWith('Resolution')) return `Reassessment after seeing preserved dissent: ${position}`
  return `Independent assessment: ${position}`
}

function phaseDecision(procedure: PhaseResult['procedure'], eligible: number, valid: number, approvals: number): EngineDecision {
  if (valid < eligible) return 'undecided'
  if (procedure === 'ConsensusPolicy') return approvals === eligible ? 'accepted' : 'rejected'
  if (procedure === 'AbsoluteMajorityPolicy') return approvals > eligible / 2 ? 'accepted' : 'rejected'
  return approvals > valid / 2 ? 'accepted' : 'rejected'
}

function aggregate(config: RunConfig, phases: PhaseResult[]): EngineDecision {
  if (phases.some((phase) => phase.decision === 'undecided')) return 'undecided'
  if (config.templateId === 'consensus') {
    if (phases.some((phase) => phase.decision === 'accepted')) return 'accepted'
    return 'rejected'
  }
  if (phases.some((phase) => phase.decision === 'rejected')) return 'rejected'
  return 'accepted'
}

function disposition(
  config: RunConfig,
  scenarioId: ScenarioId,
  engineDecision: EngineDecision,
): { status: RunStatus; reasonCodes: string[]; explanation: string } {
  if (scenarioId === 'risk') {
    return {
      status: 'human_review',
      reasonCodes: ['SYNTHETIC_INTERACTION_RISK', 'HUMAN_REVIEW_REQUIRED'],
      explanation: 'A synthetic medication interaction risk blocks release. The policy vote is shown separately; human review is a run disposition outside the current DSL.',
    }
  }
  if (engineDecision === 'undecided') {
    return {
      status: 'abstained',
      reasonCodes: ['SCRIPTED_DEADLINE_EXPIRED', 'INSUFFICIENT_VALID_PARTICIPATION', 'NO_GOVERNED_DECISION'],
      explanation: 'The scripted deadline expired without valid votes from every participant, so no governed acceptance or rejection is claimed.',
    }
  }
  if (config.templateId === 'consensus' && engineDecision === 'rejected' && scenarioId === 'split') {
    return {
      status: 'human_review',
      reasonCodes: ['CONSENSUS_UNRESOLVED', 'DISSENT_PRESERVED', 'HUMAN_REVIEW_REQUIRED'],
      explanation: 'The consensus attempt did not approve the candidate. Dissent is retained, and the unresolved run is routed to human review.',
    }
  }
  if (engineDecision === 'accepted') {
    return {
      status: 'accepted',
      reasonCodes: ['POLICY_THRESHOLD_MET', 'VALID_PARTICIPATION_COMPLETE'],
      explanation: 'All required phases approved the named candidate under their configured procedures.',
    }
  }
  return {
    status: 'rejected',
    reasonCodes: ['POLICY_THRESHOLD_NOT_MET', 'VALID_PARTICIPATION_COMPLETE'],
    explanation: 'At least one required phase did not approve the named candidate.',
  }
}

export function simulate(config: RunConfig, scenarioId: ScenarioId, governed?: EngineAudit): Simulation {
  const compiled = compileConfig(config)
  if (compiled.errors.length) throw new Error(compiled.errors.join(' '))
  const scenario = getScenario(scenarioId)
  const events: TraceEvent[] = []
  const phases: PhaseResult[] = []
  const alternatives: Simulation['alternatives'] = []
  const add = (event: Omit<TraceEvent, 'sequence'>) => events.push({ ...event, sequence: events.length + 1 })

  config.layers.forEach((layer, layerIndex) => {
    const role = layerRole(config.templateId, layerIndex, config.layers.length)
    const id = policyId(layerIndex)
    const workflowLayer = compiled.workflow.layers[layerIndex]
    add({
      type: 'phase_open',
      layerId: layer.id,
      policyId: id,
      title: `${role} opened`,
      detail: `${layer.agentCount} agents receive the named candidate. ${workflowLayer.visibility}.`,
      visibility: workflowLayer.visibility,
    })

    let approvals = 0
    let rejections = 0
    let missing = 0
    let invalidOutputs = 0
    let abstentions = 0
    const dissentIds: string[] = []
    for (let agentIndex = 0; agentIndex < layer.agentCount; agentIndex += 1) {
      const agentId = participantId(layerIndex, agentIndex)
      const vote = voteFor(scenarioId, agentIndex, layer.agentCount)
      if (vote === 'none') {
        missing += 1
        const invalid = agentIndex % 2 === 0
        if (invalid) invalidOutputs += 1
        else abstentions += 1
        add({
          type: invalid ? 'invalid_output' : 'abstention',
          layerId: layer.id,
          policyId: id,
          participantId: agentId,
          title: invalid ? `${agentId} returned invalid output` : `${agentId} abstained`,
          detail: invalid ? 'Structured response failed validation and was excluded from the ballot.' : 'The agent declared insufficient evidence and cast no vote.',
          vote: 'none',
          sourceIds: [],
          visibility: workflowLayer.visibility,
        })
      } else {
        if (vote === 'approve') approvals += 1
        else {
          rejections += 1
          dissentIds.push(agentId)
        }
        add({
          type: 'agent_output',
          layerId: layer.id,
          policyId: id,
          participantId: agentId,
          title: `${agentId} ${vote === 'approve' ? 'approved' : 'objected'}`,
          detail: outputDetail(role, scenarioId, vote, agentIndex),
          vote,
          sourceIds: sourceIdsFor(scenarioId, vote),
          visibility: workflowLayer.visibility,
        })
      }
    }

    if (layerIndex === 0 && dissentIds.length > 0 && (scenarioId === 'split' || scenarioId === 'reject')) {
      const alternative = {
        id: 'alternative_001',
        proposedBy: dissentIds[0],
        description: scenarioId === 'split'
          ? 'Advance a narrower summary that omits the disputed conclusion.'
          : 'Revise the summary to separate observed findings from unsupported claims.',
        status: 'not_advanced' as const,
      }
      alternatives.push(alternative)
      add({
        type: 'alternative',
        layerId: layer.id,
        policyId: id,
        participantId: alternative.proposedBy,
        title: `${alternative.id} retained`,
        detail: `${alternative.description} This alternative was recorded but was not the named candidate under vote.`,
        sourceIds: scenario.sourceIds,
      })
    }

    const valid = approvals + rejections
    const enginePhase = governed?.phases[layerIndex]
    if (governed && (!enginePhase || enginePhase.policyId !== id
      || enginePhase.eligible !== layer.agentCount
      || enginePhase.approvals !== approvals || enginePhase.rejections !== rejections
      || enginePhase.invalidOutputs !== invalidOutputs || enginePhase.abstentions !== abstentions
      || enginePhase.missingOutputs !== 0
      || enginePhase.closureReason !== (valid === layer.agentCount ? 'all_valid_votes' : 'scripted_deadline'))) {
      throw new Error(`Server audit does not match the scripted outputs in ${id}.`)
    }
    const decision = enginePhase?.decision ?? phaseDecision(layer.procedure, layer.agentCount, valid, approvals)
    const closureReason = enginePhase?.closureReason ?? (valid === layer.agentCount ? 'all_valid_votes' : 'scripted_deadline')
    if (closureReason === 'scripted_deadline' && decision !== 'undecided') {
      throw new Error(`Incomplete participation produced a governed decision in ${id}.`)
    }
    const threshold = layer.procedure === 'ConsensusPolicy'
      ? `${layer.agentCount} of ${layer.agentCount} approvals`
      : layer.procedure === 'AbsoluteMajorityPolicy'
        ? `more than ${layer.agentCount / 2} of ${layer.agentCount} eligible`
        : `more than ${valid / 2} of ${valid} valid votes`
    phases.push({
      layerId: layer.id,
      policyId: id,
      label: role,
      procedure: layer.procedure,
      eligible: layer.agentCount,
      valid,
      approvals,
      rejections,
      missing,
      invalidOutputs,
      abstentions,
      threshold,
      closureReason,
      decision,
      dissentIds,
    })
    if (closureReason === 'scripted_deadline') {
      add({
        type: 'scripted_deadline',
        layerId: layer.id,
        policyId: id,
        title: `${role}: scripted deadline reached`,
        detail: `After ${layer.deadlineDays ?? 1} configured day(s), ${valid}/${layer.agentCount} participants had valid votes. This is a simulated expiry; no elapsed-time engine event ran.`,
      })
    }
    add({
      type: 'phase_close',
      layerId: layer.id,
      policyId: id,
      title: `${role}: ${decision}`,
      detail: `${procedureLabel(layer.procedure)} requires ${threshold}. Counted ${approvals} approvals, ${rejections} objections, ${invalidOutputs} invalid outputs, and ${abstentions} abstentions. ${closureReason === 'scripted_deadline' ? 'No governed decision was requested from the engine.' : 'All eligible votes were submitted to the engine.'}`,
    })
  })

  if (governed && (governed.scenarioId !== scenarioId || governed.phases.length !== phases.length)) {
    throw new Error('Server audit does not match this scenario.')
  }
  const engineDecision = governed?.engineDecision ?? aggregate(config, phases)
  if (phases.some((phase) => phase.decision === 'undecided') && engineDecision !== 'undecided') {
    throw new Error('An incomplete phase produced a governed root decision.')
  }
  const { status, reasonCodes, explanation } = disposition(config, scenarioId, engineDecision)
  add({
    type: 'run_disposition',
    title: `Run status: ${status.replace('_', ' ')}`,
    detail: explanation,
  })
  return {
    scenarioId,
    scenarioLabel: scenario.label,
    candidate: scenario.candidate,
    events,
    alternatives,
    phases,
    engineDecision,
    runStatus: status,
    reasonCodes,
    explanation,
    fixtureVersion: '0.1.0',
  }
}
