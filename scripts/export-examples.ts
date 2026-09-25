import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { compileConfig } from '../src/domain/compiler'
import { createConfig, resizeLayers, templates } from '../src/domain/templates'
import { scenarios, simulate } from '../src/domain/simulator'
import type { RunConfig } from '../src/domain/types'

const outputDirectory = process.argv[2] ?? 'fixtures/policies'
mkdirSync(outputDirectory, { recursive: true })

const examples: { name: string; config: RunConfig }[] = templates.map((template) => ({
  name: template.id,
  config: createConfig(template.id),
}))
examples.push(
  { name: 'panel-expanded', config: resizeLayers(createConfig('panel'), 3) },
  { name: 'review-expanded', config: resizeLayers(createConfig('review'), 4) },
  { name: 'consensus-single', config: resizeLayers(createConfig('consensus'), 1) },
)

for (const example of examples) {
  const config = example.config
  const result = compileConfig(config)
  if (result.errors.length) throw new Error(result.errors.join(' '))
  writeFileSync(join(outputDirectory, `${example.name}.gov`), result.dsl)
  writeFileSync(join(outputDirectory, `${example.name}.workflow.json`), `${JSON.stringify(result.workflow, null, 2)}\n`)
}

const caseDirectory = 'fixtures/engine-cases'
mkdirSync(caseDirectory, { recursive: true })
for (const example of examples) {
  const config = example.config
  const compiled = compileConfig(config)
  for (const scenario of scenarios) {
    const simulation = simulate(config, scenario.id)
    const outputs = simulation.events
      .filter((event) => event.type === 'agent_output' || event.type === 'invalid_output' || event.type === 'abstention')
      .map((event) => ({
        policyId: event.policyId,
        participantId: event.participantId,
        kind: event.type === 'agent_output' ? 'vote' : event.type === 'invalid_output' ? 'invalid' : 'abstain',
        vote: event.type === 'agent_output' ? event.vote : undefined,
        rationale: event.detail,
        sourceIds: event.sourceIds,
      }))
    const fixture = {
      schemaVersion: '0.1.0',
      scenarioId: scenario.id,
      config,
      workflow: compiled.workflow,
      dsl: compiled.dsl,
      outputs,
      expected: {
        phases: simulation.phases.map((phase) => ({ policyId: phase.policyId, decision: phase.decision })),
        engineDecision: simulation.engineDecision,
        runStatus: simulation.runStatus,
      },
    }
    writeFileSync(join(caseDirectory, `${example.name}-${scenario.id}.json`), `${JSON.stringify(fixture, null, 2)}\n`)
  }
}
