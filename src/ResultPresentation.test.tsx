import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import DecisionDetails from './DecisionDetails'
import ReviewerList from './ReviewerList'
import type { RunResult } from './run'

function fixture(): RunResult {
  return {
    id: 'presentation-test', status: 'incomplete', reason: 'awaiting_responses', winner: null,
    config: { schemaVersion: '1.0', prompt: 'Question', criteria: '', strategy: 'plurality', solutions: [], reviewers: [] },
    solutions: [],
    reviews: [
      { id: 'reviewer_1', provider: 'ollama', model: 'valid-model', status: 'voted', candidateId: 'solution_1', rationale: 'A valid choice.' },
      { id: 'reviewer_2', provider: 'ollama', model: 'invalid-model', status: 'invalid', error: 'The response could not be validated.' },
      { id: 'reviewer_3', provider: 'ollama', model: 'failed-model', status: 'failed', error: 'Provider unavailable.' },
      { id: 'reviewer_4', provider: 'ollama', model: 'abstaining-model', status: 'abstained', rationale: 'Neither answer is suitable.' },
    ],
    decision: {
      status: 'pending', reason: 'awaiting_responses', counts: { solution_1: 1, solution_2: 0 },
      eligible_reviewer_ids: ['reviewer_1', 'reviewer_2', 'reviewer_3', 'reviewer_4'],
      valid_vote_count: 1, minimum_participants: 4, winner_element_id: null,
      missing_reviewer_ids: ['reviewer_2', 'reviewer_3'], abstained_reviewer_ids: ['reviewer_4'], closure_reason: null,
    },
  }
}

const renderReviews = (result: RunResult) => renderToStaticMarkup(<ReviewerList result={result} providers={[{ id: 'ollama', name: 'Ollama (local)' }]} />)
const renderDetails = (result: RunResult) => renderToStaticMarkup(<DecisionDetails result={result} />)

describe('reviewer presentation', () => {
  it('separates validated choices, invalid responses, failures, and explicit abstentions', () => {
    const html = renderReviews(fixture())
    expect(html).toContain('>Answer 1</span>')
    expect(html).toContain('>Invalid response<span')
    expect(html).toContain('>Review failed<span')
    expect(html).toContain('>Abstained</span>')
    expect(html.match(/Missing from ballot/g)).toHaveLength(2)
    expect(html).toContain('Ollama (local): valid-model')
    expect(html).toContain('Neither answer is suitable.')
    expect(html).not.toContain('Advisory')
  })

  it('takes leader identity and missing reviews from the engine while advisory failures remain advisory', () => {
    const result = fixture()
    result.config.strategy = 'leader_driven'
    result.config.leaderId = 'reviewer_1'
    result.decision!.eligible_reviewer_ids = ['reviewer_2']
    result.decision!.missing_reviewer_ids = ['reviewer_2']
    result.decision!.abstained_reviewer_ids = []
    const html = renderReviews(result)
    expect(html).toContain('Reviewer 2<span class="reviewer-role">Leader</span>')
    expect(html.match(/>Advisory</g)).toHaveLength(3)
    expect(html.match(/Missing from ballot/g)).toHaveLength(1)
    expect(html).toContain('Review failed</span>')
  })

  it('uses the configured leader while evaluation is unavailable and does not infer missing reviews', () => {
    const result = fixture()
    result.config.strategy = 'leader_driven'
    result.config.leaderId = 'reviewer_3'
    result.decision = null
    const html = renderReviews(result)
    expect(html).toContain('Reviewer 3<span class="reviewer-role">Leader</span>')
    expect(html).not.toContain('Missing from ballot')
  })

  it('does not display a candidate as a validated choice for other statuses', () => {
    const result = fixture()
    result.reviews = [{ id: 'reviewer_1', provider: 'ollama', model: 'model', status: 'invalid', candidateId: 'solution_2' }]
    expect(renderReviews(result)).toContain('Invalid response')
    expect(renderReviews(result)).not.toContain('Answer 2')
    result.reviews[0].status = 'unrecognized'
    expect(renderReviews(result)).toContain('No valid choice')
    expect(renderReviews(result)).not.toContain('Answer 2')
  })

  it('provides an empty state and escapes provider error and rationale text', () => {
    const result = fixture()
    result.reviews[0].rationale = '<script>untrusted rationale</script>'
    result.reviews[1].error = '<script>untrusted error</script>'
    const html = renderReviews(result)
    expect(html).not.toContain('<script>')
    expect(html).toContain('&lt;script&gt;untrusted rationale')
    expect(html).toContain('&lt;script&gt;untrusted error')
    result.reviews = []
    expect(renderReviews(result)).toContain('No reviewer responses are available.')
  })
})

describe('engine decision presentation', () => {
  it('hides decision details when governance evaluation did not run', () => {
    const result = fixture()
    result.decision = null
    expect(renderDetails(result)).toBe('')
  })

  it('shows engine counts and participation without deriving them from reviewer cards', () => {
    const result = fixture()
    result.reviews = []
    result.decision!.counts = { solution_1: 7, solution_2: 2 }
    result.decision!.valid_vote_count = 9
    result.decision!.minimum_participants = 10
    const html = renderDetails(result)
    expect(html).toContain('9 valid choices / minimum 10')
    expect(html).toContain('<td>Answer 1</td><td>7</td>')
    expect(html).toContain('<td>Answer 2</td><td>2</td>')
    expect(html).toContain('<dt>Missing reviews</dt><dd>Reviewer 2, Reviewer 3</dd>')
    expect(html).toContain('<dt>Abstentions</dt><dd>Reviewer 4</dd>')
    expect(html.indexOf('Missing reviews')).toBeLessThan(html.indexOf('<details'))
  })

  it.each([
    ['all_responses', 'no_decision', 'All eligible reviewers responded'],
    ['deadline', 'no_decision', 'Ballot closed at its deadline'],
    [null, 'pending', 'Ballot pending'],
    [null, 'no_decision', 'Closure not reported'],
    ['future_closure', 'no_decision', 'Engine closure: future_closure'],
  ])('renders closure %s and status %s accurately', (closure, status, message) => {
    const result = fixture()
    result.decision!.closure_reason = closure
    result.decision!.status = status!
    expect(renderDetails(result)).toContain(message)
  })

  it('names empty participation lists and explains the leader-only ballot', () => {
    const result = fixture()
    result.config.strategy = 'leader_driven'
    result.decision!.missing_reviewer_ids = []
    result.decision!.abstained_reviewer_ids = []
    const html = renderDetails(result)
    expect(html).toContain('<dt>Missing reviews</dt><dd>None</dd>')
    expect(html).toContain('<dt>Abstentions</dt><dd>None</dd>')
    expect(html).toContain('Only the leader participates in this ballot; other reviews are advisory.')
  })
})
