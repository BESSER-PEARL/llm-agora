import { getTemplate, layerRole, layerVisibility } from './templates'
import type { RunConfig, WorkflowSpec } from './types'

export interface Compilation {
  dsl: string
  workflow: WorkflowSpec
  errors: string[]
  warnings: string[]
}

export function participantId(layerIndex: number, agentIndex: number): string {
  return `agent_l${layerIndex + 1}_${String(agentIndex + 1).padStart(2, '0')}`
}

export function policyId(layerIndex: number): string {
  return `policy_l${layerIndex + 1}`
}

export function validateConfig(config: RunConfig): { errors: string[]; warnings: string[] } {
  const template = getTemplate(config.templateId)
  const errors: string[] = []
  const warnings: string[] = []

  if (config.layers.length < template.minLayers || config.layers.length > template.maxLayers) {
    errors.push(`${template.name} requires ${template.minLayers}–${template.maxLayers} layers.`)
  }
  config.layers.forEach((layer, index) => {
    if (!Number.isInteger(layer.agentCount) || layer.agentCount < 1 || layer.agentCount > 8) {
      errors.push(`Layer ${index + 1} needs 1–8 agents.`)
    }
    const deadlineDays = layer.deadlineDays ?? 1
    if (!Number.isInteger(deadlineDays) || deadlineDays < 1 || deadlineDays > 365) {
      errors.push(`Layer ${index + 1} needs a deadline of 1–365 whole days.`)
    }
    if (config.templateId === 'consensus' && index === 0 && layer.procedure !== 'ConsensusPolicy') {
      errors.push('The first consensus layer must use ConsensusPolicy.')
    }
  })
  warnings.push('A local Python API compiles this form and evaluates scripted ballots with the Governance Decision Engine. Start it before running a scenario.')
  warnings.push('Abstention and human review are run statuses; the current DSL does not encode them.')
  warnings.push('Incomplete ballots are held without a governed decision. Provider calls and elapsed-time deadline execution are not enabled.')
  return { errors, warnings }
}

export function buildWorkflowSpec(config: RunConfig): WorkflowSpec {
  return {
    schemaVersion: '0.1.0',
    templateId: config.templateId,
    candidateId: 'candidate_001',
    scopeId: 'deliberation_demo',
    layers: config.layers.map((layer, index) => ({
      id: layer.id,
      policyId: policyId(index),
      label: `Layer ${index + 1}`,
      role: layerRole(config.templateId, index, config.layers.length),
      agentIds: Array.from({ length: layer.agentCount }, (_, agentIndex) => participantId(index, agentIndex)),
      visibility: layerVisibility(config.templateId, index),
      execution: config.templateId === 'panel' ? 'parallel' : 'sequential',
    })),
  }
}

function singlePolicy(config: RunConfig, index: number, nested: boolean): string[] {
  const layer = config.layers[index]
  const id = policyId(index)
  const indent = nested ? '        ' : ''
  const ids = Array.from({ length: layer.agentCount }, (_, agentIndex) => participantId(index, agentIndex))
  const lines = [
    `${indent}${layer.procedure} ${id} {`,
    ...(!nested ? [`${indent}    Scope: deliberation_demo`] : []),
    `${indent}    DecisionType as BooleanDecision`,
    `${indent}    Participant list: ${ids.join(', ')}`,
    `${indent}    Conditions:`,
    `${indent}        Deadline: ${layer.deadlineDays ?? 1} days`,
    `${indent}        MinParticipants: ${layer.agentCount}`,
  ]
  if (layer.procedure !== 'ConsensusPolicy') {
    lines.push(`${indent}    Parameters:`, `${indent}        ratio: 0.5`)
  }
  lines.push(`${indent}}`)
  return lines
}

export function compileConfig(config: RunConfig): Compilation {
  const { errors, warnings } = validateConfig(config)
  const workflow = buildWorkflowSpec(config)
  if (errors.length > 0) return { dsl: '', workflow, errors, warnings }

  const agentIds = workflow.layers.flatMap((layer) => layer.agentIds)
  const lines = [
    'Scopes:',
    '    Projects: deliberation_demo',
    'Participants:',
    '    Individuals:',
    ...agentIds.map((id, index) => `        (Agent) ${id}${index < agentIds.length - 1 ? ',' : ''}`),
    '',
  ]

  if (config.layers.length === 1) {
    lines.push(...singlePolicy(config, 0, false))
  } else {
    lines.push(
      'ComposedPolicy deliberation_policy {',
      '    Scope: deliberation_demo',
      '    Order:',
      `        Execution: ${config.templateId === 'panel' ? 'parallel' : 'sequential'}`,
      `        RequireAll: ${config.templateId === 'consensus' ? 'false' : 'true'}`,
      '        CarryOver: false',
      '    Phases {',
    )
    config.layers.forEach((_, index) => {
      lines.push(...singlePolicy(config, index, true))
      if (index < config.layers.length - 1) lines.push('')
    })
    lines.push('    }', '}')
  }
  return { dsl: `${lines.join('\n')}\n`, workflow, errors, warnings }
}

export async function fingerprint(config: RunConfig, dsl: string): Promise<string> {
  const payload = JSON.stringify({ schemaVersion: config.schemaVersion, config, dsl })
  const bytes = new TextEncoder().encode(payload)
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}
