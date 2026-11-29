import { describe, expect, it } from 'vitest'
import expectedResults from '../fixtures/demo/expected-results.json'
import { offlineScenarios } from './offline'
import { describeClosure, describeOutcome } from './result'
import type { RunResult } from './run'

function fixture(id: keyof typeof expectedResults): RunResult {
  const expected = structuredClone(expectedResults[id])
  const config = structuredClone(offlineScenarios.find(scenario => scenario.id === id)!.config)
  const solutions = config.solutions.map(agent => ({ ...agent,
    status: (expected.solutionStatuses as Record<string, string>)[agent.id], text: 'Artificial answer' }))
  return { id, config, status: expected.status, reason: expected.reason, solutions,
    reviews: config.reviewers.filter(agent => agent.id in expected.reviewStatuses).map(agent => ({ ...agent,
      status: (expected.reviewStatuses as Record<string, string>)[agent.id] })),
    winner: solutions.find(solution => solution.id === expected.winnerId) ?? null, decision: expected.decision }
}

describe('outcome explanations', () => {
  it('names the majority winner in the headline while clearly labelling the decision partial', () => {
    const result = fixture('missing')
    result.config.strategy = 'majority'
    result.partialDecision = { status: 'selected', reason: 'threshold_met', winner: result.solutions[1],
      counts: { solution_1: 0, solution_2: 2 }, validVoteCount: 2,
      missingReviewerIds: ['reviewer_3'], abstainedReviewerIds: [] }
    result.reviewRecovery = { token: 'saved' }
    const description = describeOutcome(result)
    expect(description.title).toBe('Answer 2 wins — partial decision')
    expect(description.label).toBe('Partial decision')
    expect(description.explanation).toContain('2 of 2 valid choices')
    expect(description.explanation).toContain('1 review is missing')
    expect(description.explanation).toContain('Run reviews only')
    expect(result.winner).toBeNull()
  })
  it.each([
    ['generation-failed', 'Answer generation failed', 'Failed', 'Reviews and governance evaluation were not run.'],
    ['missing', 'Review incomplete', 'Incomplete', 'remains pending because eligible reviews are missing'],
    ['tie', 'No answer selected', 'Tie', 'highest engine vote count is tied'],
    ['majority-boundary', 'No answer selected', 'Threshold not met', 'configured vote-share threshold'],
    ['participation', 'No answer selected', 'Insufficient participation', 'minimum participation requirement was not met'],
    ['all-abstain', 'No answer selected', 'Insufficient participation', 'minimum participation requirement was not met'],
  ] as const)('describes the engine outcome for %s', (id, title, label, explanation) => {
    const description = describeOutcome(fixture(id))
    expect(description.title).toBe(title)
    expect(description.label).toBe(label)
    expect(description.explanation).toContain(explanation)
    expect(description.announcement).toBe(`${title}. ${description.explanation}`)
  })

  it('identifies the missing leader and makes clear the pending ballot will not collect more reviews', () => {
    const result = fixture('leader-missing')
    // The engine's eligible reviewer takes precedence over the configuration fallback.
    result.config.leaderId = 'reviewer_3'
    const description = describeOutcome(result)
    expect(description.explanation).toContain('Reviewer 2, the designated leader, has no validated review')
    expect(description.explanation).toContain('Advisory reviews cannot select an answer')
    expect(description.explanation).toContain('remains pending. This run will collect no further reviews')
    expect(description.explanation).not.toContain('abstain')
  })

  it('offers saved-answer recovery instead of saying reviews cannot continue', () => {
    const result = { ...fixture('missing'), reviewRecovery: { token: 'saved-answers' } }
    const description = describeOutcome(result)
    expect(description.explanation).toContain('reconfigure reviewers and rerun reviews using the saved answers')
    expect(description.explanation).not.toContain('no further reviews')
  })

  it('treats a pending engine decision as incomplete even with an unfamiliar run status', () => {
    const result = fixture('missing')
    result.status = 'future_pending_status'
    expect(describeOutcome(result).label).toBe('Incomplete')
  })

  it('reports an explicit leader abstention only when the engine records one', () => {
    const result = fixture('leader-missing')
    Object.assign(result, { status: 'no_decision', reason: 'insufficient_participation' })
    Object.assign(result.decision!, { status: 'no_decision', reason: 'insufficient_participation',
      missing_reviewer_ids: [], abstained_reviewer_ids: ['reviewer_2'], closure_reason: 'all_responses' })
    expect(describeOutcome(result).explanation).toContain('Reviewer 2, the designated leader, explicitly abstained')
    expect(describeOutcome(result).explanation).toContain('Advisory reviews cannot select an answer')
    result.decision!.abstained_reviewer_ids = []
    expect(describeOutcome(result).explanation).not.toContain('abstain')
  })

  it('keeps awaiting retry confirmation distinct from a completed result', () => {
    const result = fixture('missing')
    Object.assign(result, { status: 'awaiting_review_confirmation', reason: 'invalid_reviews', decision: null })
    const description = describeOutcome(result)
    expect(description.title).toBe('Awaiting reviewer decision')
    expect(description.label).toBe('Awaiting confirmation')
    expect(description.explanation).toContain('before the final governance evaluation')
    expect(description.announcement).not.toContain('Run finished')
  })

  it('preserves the selected-answer explanation from engine counts', () => {
    const description = describeOutcome(fixture('plurality'))
    expect(description.title).toBe('Selected answer')
    expect(description.label).toBe('Selected')
    expect(description.explanation).toBe('Answer 2 received the most votes: 2 of 5.')
  })

  it('uses the engine reason without inferring a different outcome from votes or counts', () => {
    const result = fixture('tie')
    result.reason = 'threshold_not_met'
    result.decision!.counts = { solution_1: 99, solution_2: 0 }
    result.reviews.forEach(review => Object.assign(review, { status: 'voted', candidateId: 'solution_1' }))
    expect(describeOutcome(result).label).toBe('Tie')
    expect(result.winner).toBeNull()
  })

  it('uses neutral explanations for unknown reasons and statuses without choosing an answer', () => {
    const result = fixture('tie')
    result.decision!.reason = 'future_engine_reason'
    expect(describeOutcome(result)).toMatchObject({ title: 'No answer selected', label: 'No decision' })
    expect(describeOutcome(result).explanation).toContain('Engine reason: future_engine_reason')
    result.status = 'future_run_status'
    expect(describeOutcome(result)).toMatchObject({ title: 'Outcome unavailable', label: 'Unknown outcome' })
    expect(describeOutcome(result).explanation).toContain('future_run_status')
  })
})

describe('ballot closure explanations', () => {
  it.each([
    ['all_responses', 'no_decision', 'All eligible reviewers responded'],
    ['deadline', 'no_decision', 'Ballot closed at its deadline'],
    [null, 'pending', 'Ballot pending'],
    [null, 'no_decision', 'Closure not reported'],
    ['future_closure', 'no_decision', 'Engine closure: future_closure'],
  ])('describes closure %s with status %s', (closure, status, expected) => {
    const decision = fixture('tie').decision!
    decision.closure_reason = closure
    decision.status = status!
    expect(describeClosure(decision)).toBe(expected)
  })
})
