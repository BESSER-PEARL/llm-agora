import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import WinnerPage from './WinnerPage'
import type { Output, RunResult, Strategy } from './run'

function fixture(strategy: Strategy = 'plurality'): RunResult {
  const solutions: Output[] = [1, 2, 3].map(index => ({ id: `solution_${index}`, provider: 'ollama', model: `model-${index}`, status: 'completed', text: `Original answer ${index}\nSecond line.` }))
  const reviews: Output[] = [1, 2, 3, 4].map(index => ({ id: `reviewer_${index}`, provider: 'ollama', model: 'review-model',
    status: 'voted', candidateId: index < 4 ? 'solution_2' : 'solution_1', rationale: `Reason from reviewer ${index}.` }))
  return { id: 'test-run', status: 'selected', reason: 'threshold_met', winner: solutions[1], solutions, reviews,
    config: { schemaVersion: '1.0', prompt: 'Original question', criteria: 'Prefer clear reasoning', strategy,
      solutions: solutions.map(({ id, provider, model }) => ({ id, provider, model })),
      reviewers: reviews.map(({ id, provider, model }) => ({ id, provider, model })),
      ...(strategy === 'leader_driven' ? { leaderId: 'reviewer_2' } : strategy === 'plurality' ? {} : { ratio: 0.5 }) },
    decision: { status: 'selected', reason: 'threshold_met', counts: { solution_1: 1, solution_2: 3, solution_3: 0 },
      eligible_reviewer_ids: reviews.map(review => review.id), valid_vote_count: 4, minimum_participants: 4,
      winner_element_id: 'solution_2', missing_reviewer_ids: [], abstained_reviewer_ids: [], closure_reason: 'all_responses' } }
}
const render = (result: RunResult) => renderToStaticMarkup(<WinnerPage result={result} providers={[{ id: 'ollama', name: 'Ollama (local)' }]} onBack={() => {}} />)

describe('selected answer page', () => {
  it('leads with the original selected text and explains the plurality result from engine counts', () => {
    const result = fixture()
    const html = render(result)
    expect(html).toContain('Answer 2 received the most votes: 3 of 4.')
    expect(html).toContain(result.winner!.text)
    expect(html.indexOf(result.winner!.text!)).toBeLessThan(html.indexOf('Other answers'))
    expect(html).toContain('Copy Answer 2')
    expect(html).toContain('Back to setup')
  })
  it('keeps non-selected answers and reviewer rationales behind native disclosures', () => {
    const html = render(fixture())
    expect(html.match(/class="alternative-answer"/g)).toHaveLength(2)
    expect(html).toContain('1 vote')
    expect(html).toContain('0 votes')
    expect(html).toContain('Reason from reviewer 4.')
    expect(html).not.toMatch(/<details[^>]*\sopen(?:[\s=>])/)
  })
  it('uses valid cast votes for majority when another reviewer abstains', () => {
    const result = fixture('majority')
    result.decision!.counts = { solution_1: 1, solution_2: 2, solution_3: 0 }
    result.decision!.valid_vote_count = 3
    result.decision!.abstained_reviewer_ids = ['reviewer_4']
    result.reviews[2].candidateId = 'solution_1'
    Object.assign(result.reviews[3], { status: 'abstained', candidateId: null })
    const html = render(result)
    expect(html).toContain('2 of 3 valid votes, exceeding the 50% majority threshold')
    expect(html).toContain('Abstained')
  })
  it('uses all eligible reviewers for absolute majority', () => {
    const result = fixture('absolute_majority')
    result.decision!.counts.solution_1 = 0
    result.decision!.valid_vote_count = 3
    result.decision!.abstained_reviewer_ids = ['reviewer_4']
    Object.assign(result.reviews[3], { status: 'abstained', candidateId: null })
    expect(render(result)).toContain('3 of 4 eligible reviewers, exceeding the 50% absolute majority threshold')
  })
  it('describes the ratio-1 unanimity exception without claiming to exceed 100%', () => {
    const result = fixture('majority')
    result.config.ratio = 1
    result.decision!.counts.solution_2 = 4
    result.decision!.counts.solution_1 = 0
    result.reviews[3].candidateId = 'solution_2'
    expect(render(result)).toContain('satisfying the 100% threshold')
    expect(render(result)).not.toContain('exceeding the 100%')
  })
  it('explains a below-half majority winner when its configured threshold is zero', () => {
    const result = fixture('majority')
    result.config.ratio = 0
    const extraSolution: Output = { id: 'solution_4', provider: 'ollama', model: 'model-4', status: 'completed', text: 'Fourth answer' }
    result.solutions.push(extraSolution)
    result.config.solutions.push({ id: extraSolution.id, provider: extraSolution.provider, model: extraSolution.model })
    const extraReview: Output = { id: 'reviewer_5', provider: 'ollama', model: 'review-model', status: 'voted', candidateId: 'solution_4', rationale: 'Fifth review' }
    result.reviews.push(extraReview)
    result.config.reviewers.push({ id: extraReview.id, provider: extraReview.provider, model: extraReview.model })
    result.decision!.eligible_reviewer_ids.push(extraReview.id)
    result.reviews[2].candidateId = 'solution_1'
    result.reviews[3].candidateId = 'solution_3'
    result.decision!.counts = { solution_1: 1, solution_2: 2, solution_3: 1, solution_4: 1 }
    result.decision!.valid_vote_count = 5
    expect(render(result)).toContain('2 of 5 valid votes, exceeding the 0% majority threshold')
  })
  it('identifies the designated leader and advisory choices without counting advisory votes', () => {
    const result = fixture('leader_driven')
    result.decision!.eligible_reviewer_ids = ['reviewer_2']
    result.decision!.counts = { solution_1: 0, solution_2: 1, solution_3: 0 }
    result.decision!.valid_vote_count = 1
    result.decision!.minimum_participants = 1
    result.reviews[0].candidateId = 'solution_1'
    result.reviews[2].candidateId = 'solution_1'
    const html = render(result)
    expect(html).toContain('Reviewer 2 selected Answer 2. Other reviews were advisory.')
    expect(html).toContain('Reason from reviewer 2.')
    expect(html).toContain('Leader')
    expect(html.match(/>Advisory</g)).toHaveLength(3)
    expect(html).toContain('Not selected by leader')
    expect(html).not.toContain('0 votes')
  })
  it('keeps failed generation separate from answers rejected by the policy', () => {
    const result = fixture()
    Object.assign(result.solutions[2], { status: 'failed', text: undefined, error: 'Model unavailable' })
    delete result.decision!.counts.solution_3
    const html = render(result)
    expect(html.match(/class="alternative-answer"/g)).toHaveLength(1)
    expect(html).toContain('Unavailable answers (1)')
    expect(html).toContain('Model unavailable')
  })
  it('renders untrusted answer text as text', () => {
    const result = fixture()
    result.winner!.text = '<script>alert("example")</script>'
    expect(render(result)).not.toContain('<script>')
    expect(render(result)).toContain('&lt;script&gt;')
  })
  it('does not create a selected answer page for a run without an engine winner', () => {
    const result = fixture()
    result.winner = null
    expect(render(result)).toBe('')
  })
})
