import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import PartialDecision from './PartialDecision'
import { defaultOfflineScenario } from './offline'
import type { RunResult } from './run'

function fixture(): RunResult {
  return { id: 'partial', config: defaultOfflineScenario.config, status: 'incomplete', reason: 'missing',
    solutions: [], reviews: [], winner: null, decision: null,
    partialDecision: { status: 'selected', reason: 'threshold_met',
      winner: { id: 'solution_1', provider: 'openai', model: 'test', status: 'completed', text: 'Saved provisional answer' },
      counts: { solution_1: 2, solution_2: 0 }, validVoteCount: 2, missingReviewerIds: ['reviewer_3'], abstainedReviewerIds: [] } }
}

it('shows provisional answer, votes, and missing reviewers with a partial label', () => {
  const html = renderToStaticMarkup(<PartialDecision result={fixture()} />)
  expect(html).toContain('Partial decision — Answer 1')
  expect(html).toContain('Provisional answer')
  expect(html).toContain('Saved provisional answer')
  expect(html).toContain('review process is incomplete')
  expect(html).toContain('Reviewer 3')
  expect(html).toContain('Votes received')
  expect(html).not.toContain('Selected answer')
})

it('shows a tie without inventing a provisional answer', () => {
  const result = fixture()
  result.partialDecision = { ...result.partialDecision!, winner: null, status: 'no_decision', reason: 'tie' }
  const html = renderToStaticMarkup(<PartialDecision result={result} />)
  expect(html).toContain('Partial decision — no answer selected yet')
  expect(html).toContain('available votes are tied')
  expect(html).not.toContain('Saved provisional answer')
})

it('does not show a partial decision for a complete run', () => {
  expect(renderToStaticMarkup(<PartialDecision result={{ ...fixture(), partialDecision: undefined }} />)).toBe('')
})
