import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
import ReviewRecoveryPanel from './ReviewRecoveryPanel'
import { defaultOfflineScenario } from './offline'
import type { RunResult } from './run'

it('offers review-only recovery with original answers retained and editable reviewers', () => {
  const result: RunResult = { id: 'saved', config: defaultOfflineScenario.config, status: 'incomplete',
    reason: 'missing reviews', solutions: [], reviews: [], winner: null, decision: null, reviewRecovery: { token: 'secret-token' } }
  const html = renderToStaticMarkup(<ReviewRecoveryPanel result={result} models={[]} providers={[]} busy={false}
    onConnections={vi.fn()} onRerun={vi.fn()} />)
  expect(html).toContain('Rerun reviews only')
  expect(html).toContain('Manage reviewer connections')
  expect(html).toContain('solution agents will not run again')
  expect(html).toContain('recovery-reviewer-count')
  expect(html).toContain('>9</option>')
  expect(html).not.toContain('>10</option>')
  expect(html).not.toContain('secret-token')
})
