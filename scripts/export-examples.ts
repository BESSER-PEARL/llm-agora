import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { compileConfig } from '../src/domain/compiler'
import { createConfig, resizeLayers, templates } from '../src/domain/templates'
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
