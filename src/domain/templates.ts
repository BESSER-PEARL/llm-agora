import type { LayerConfig, Procedure, RunConfig, TemplateId } from './types'

export interface TemplateInfo {
  id: TemplateId
  number: string
  name: string
  shortName: string
  description: string
  icon: string
  minLayers: number
  maxLayers: number
  defaultCounts: number[]
  defaultProcedures: Procedure[]
  accent: string
}

export const templates: TemplateInfo[] = [
  {
    id: 'panel',
    number: '01',
    name: 'Independent panel',
    shortName: 'Panel',
    description: 'Parallel, independent assessments followed by a governed vote.',
    icon: '◈',
    minLayers: 1,
    maxLayers: 3,
    defaultCounts: [5],
    defaultProcedures: ['MajorityPolicy'],
    accent: 'teal',
  },
  {
    id: 'review',
    number: '02',
    name: 'Solve & review',
    shortName: 'Review',
    description: 'Solvers contribute, blinded reviewers assess, and a final gate approves.',
    icon: '◇',
    minLayers: 2,
    maxLayers: 4,
    defaultCounts: [3, 2, 3],
    defaultProcedures: ['MajorityPolicy', 'AbsoluteMajorityPolicy', 'AbsoluteMajorityPolicy'],
    accent: 'blue',
  },
  {
    id: 'consensus',
    number: '03',
    name: 'Consensus & dissent',
    shortName: 'Consensus',
    description: 'Attempt consensus, retain objections, and route unresolved cases to review.',
    icon: '◎',
    minLayers: 1,
    maxLayers: 3,
    defaultCounts: [4, 3],
    defaultProcedures: ['ConsensusPolicy', 'ConsensusPolicy'],
    accent: 'violet',
  },
]

export const procedures: { id: Procedure; label: string; description: string }[] = [
  { id: 'MajorityPolicy', label: 'Majority', description: 'More than half of valid votes cast approve.' },
  { id: 'AbsoluteMajorityPolicy', label: 'Absolute majority', description: 'More than half of all eligible agents approve.' },
  { id: 'ConsensusPolicy', label: 'Consensus', description: 'Every eligible agent approves.' },
]

export function getTemplate(id: TemplateId): TemplateInfo {
  return templates.find((template) => template.id === id)!
}

export function createConfig(templateId: TemplateId): RunConfig {
  const template = getTemplate(templateId)
  return {
    schemaVersion: '0.1.0',
    templateId,
    layers: template.defaultCounts.map((count, index) => ({
      id: `layer_${index + 1}`,
      agentCount: count,
      procedure: template.defaultProcedures[index] ?? 'MajorityPolicy',
      deadlineDays: 1,
    })),
  }
}

export function resizeLayers(config: RunConfig, nextCount: number): RunConfig {
  const template = getTemplate(config.templateId)
  const count = Math.min(template.maxLayers, Math.max(template.minLayers, nextCount))
  const layers: LayerConfig[] = Array.from({ length: count }, (_, index) =>
    config.layers[index] ? { ...config.layers[index] } : {
      id: `layer_${index + 1}`,
      agentCount: template.defaultCounts[index] ?? 3,
      procedure: template.defaultProcedures[index] ?? 'MajorityPolicy',
      deadlineDays: 1,
    },
  )
  return { ...config, layers }
}

export function layerRole(templateId: TemplateId, index: number, total: number): string {
  if (templateId === 'panel') return total === 1 ? 'Independent voters' : `Independent panel ${index + 1}`
  if (templateId === 'review') {
    if (index === 0) return 'Solvers'
    if (index === total - 1) return 'Approval gate'
    return index === 1 ? 'Blinded reviewers' : 'Evidence verifiers'
  }
  return index === 0 ? 'Consensus attempt' : `Resolution round ${index + 1}`
}

export function layerVisibility(templateId: TemplateId, index: number): string {
  if (templateId === 'review' && index > 0) return 'Candidate and anonymized prior findings; identities hidden'
  if (templateId === 'consensus' && index > 0) return 'Candidate and dissent from the preceding round'
  return 'Candidate only; peer outputs hidden until layer closes'
}

export function procedureLabel(procedure: Procedure): string {
  return procedures.find((item) => item.id === procedure)!.label
}
