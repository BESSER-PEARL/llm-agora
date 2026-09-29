import { describe, expect, it } from 'vitest'
import { compileConfig } from './compiler'
import { simulate } from './simulator'
import { createConfig, resizeLayers } from './templates'

describe('deterministic policy compilation', () => {
  it('produces identical DSL for the same form values', () => {
    const config = createConfig('review')
    const first = compileConfig(config)
    const second = compileConfig(config)
    expect(first.errors).toEqual([])
    expect(first.dsl).toBe(second.dsl)
    expect(first.dsl).toContain('ComposedPolicy deliberation_policy')
    expect(first.dsl).toContain('RequireAll: true')
    expect(first.dsl).toContain('MinParticipants: 3')
    expect(first.workflow.layers[1].visibility).toContain('identities hidden')
  })

  it('keeps existing participant IDs when layers or agents are added', () => {
    const original = createConfig('panel')
    const expanded = resizeLayers(original, 2)
    expanded.layers[0].agentCount += 1
    const first = compileConfig(original)
    const second = compileConfig(expanded)
    expect(first.workflow.layers[0].agentIds).toEqual(second.workflow.layers[0].agentIds.slice(0, 5))
    expect(second.dsl).toContain('agent_l2_01')
  })

  it('compiles a changed deadline for its own layer and rejects invalid durations', () => {
    const config = createConfig('review')
    config.layers[1].deadlineDays = 10
    const compiled = compileConfig(config)
    expect(compiled.errors).toEqual([])
    expect(compiled.dsl.match(/Deadline: 10 days/g)).toHaveLength(1)
    expect(compiled.dsl.match(/Deadline: 1 days/g)).toHaveLength(2)
    config.layers[1].deadlineDays = 0
    expect(compileConfig(config).errors).toContain('Layer 2 needs a deadline of 1–365 whole days.')
  })
})

describe('simulated dispositions', () => {
  it('covers acceptance, rejection, abstention, and human review with distinct causes', () => {
    const panel = createConfig('panel')
    expect(simulate(panel, 'support').runStatus).toBe('accepted')
    expect(simulate(panel, 'reject').runStatus).toBe('rejected')
    const missing = simulate(panel, 'missing')
    expect(missing.runStatus).toBe('abstained')
    expect(missing.engineDecision).toBe('undecided')
    expect(missing.phases[0].valid).toBe(0)
    expect(missing.phases[0].invalidOutputs + missing.phases[0].abstentions).toBe(missing.phases[0].eligible)
    expect(missing.phases[0].closureReason).toBe('scripted_deadline')
    expect(missing.events.some((event) => event.type === 'scripted_deadline')).toBe(true)
    const risk = simulate(panel, 'risk')
    expect(risk.runStatus).toBe('human_review')
    expect(risk.engineDecision).toBe('accepted')
  })

  it('preserves dissent in a failed consensus attempt', () => {
    const run = simulate(createConfig('consensus'), 'split')
    expect(run.runStatus).toBe('human_review')
    expect(run.phases.some((phase) => phase.dissentIds.length > 0)).toBe(true)
    expect(run.reasonCodes).toContain('DISSENT_PRESERVED')
    expect(run.alternatives).toEqual([
      expect.objectContaining({ id: 'alternative_001', status: 'not_advanced' }),
    ])
  })
})
