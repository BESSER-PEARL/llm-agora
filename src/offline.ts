import type { AgentConfig, Model, Output, RunConfig, RunResult, Strategy } from './run'

// Authored examples, not engine recordings or a voting implementation. Every
// count, eligibility list and outcome below is supplied explicitly.
export type OfflineScenario = {
  id: string; label: string; description: string; config: RunConfig
  result: RunResult | null; connectionError?: string; requestError?: string
}
export const offlineDelayMs = 450
const prompt = 'Propose a practical plan for a small team to document its project.'
const criteria = 'Prefer clear steps, named responsibilities, and time for review.'
const texts = [
  'Start with a shared outline. Ask each teammate to document one area, then combine the drafts.\n\nKeep a list of questions for the next team meeting.',
  '1. Agree on the audience and a short outline.\n2. Assign one owner to each section.\n3. Draft the setup steps and one worked example.\n4. Have a teammate try the instructions and record gaps.\n5. Review the draft together and schedule a small maintenance check.\n\nReserve time for feedback before calling the document complete.',
  'Record a walkthrough first, then use it to draft a quick reference.\n\nThis gives the team a starting point, but the written instructions still need review.',
  'Write a checklist for each task and collect them in one folder.\n\nAssign a maintainer to check the links at the next milestone.',
]
const agent = (kind: 'solution' | 'reviewer', index: number): AgentConfig => ({
  id: `${kind}_${index}`, provider: 'openai', model: `demo-${kind}-${index}`,
})
export const offlineModels: Model[] = (['openai', 'anthropic', 'ollama', 'litellm'] as const).flatMap(provider =>
  [...Array.from({ length: 4 }, (_, i) => agent('solution', i + 1)),
    ...Array.from({ length: 5 }, (_, i) => agent('reviewer', i + 1))].map(item => ({
    id: `${provider}:${item.model}`, provider, model: item.model, name: `Demo ${item.model.replace('demo-', '').replace('-', ' ')}`,
  })))

type ReviewSpec = number | 'abstained' | 'invalid' | 'failed'
function config(strategy: Strategy, solutions: number, reviewers: number, policy: { ratio?: number; leaderId?: string } = {}): RunConfig {
  return { schemaVersion: '1.0', prompt, criteria, strategy, ...policy,
    solutions: Array.from({ length: solutions }, (_, i) => agent('solution', i + 1)),
    reviewers: Array.from({ length: reviewers }, (_, i) => agent('reviewer', i + 1)) }
}
function reviews(specs: ReviewSpec[]): Output[] {
  return specs.map((choice, i) => ({ ...agent('reviewer', i + 1),
    ...(typeof choice === 'number' ? { status: 'voted', candidateId: `solution_${choice}`,
      rationale: choice === 2 ? 'The plan names owners, includes a worked example, and leaves time for review.'
        : `I prefer the approach in Answer ${choice} for this team.` }
      : choice === 'abstained' ? { status: choice, candidateId: null, rationale: 'I cannot endorse an answer against all the criteria.' }
        : { status: choice, candidateId: null, error: choice === 'invalid'
          ? 'Simulated invalid review: the choice does not identify an available answer.' : 'Simulated reviewer request failed.' }) }))
}
const reviewerIds = (...indices: number[]) => indices.map(index => `reviewer_${index}`)
function decision(counts: number[], eligible: number[], valid: number, minimum: number, winner: number | null,
  reason = 'threshold_met', abstained: number[] = [], missing: number[] = []): NonNullable<RunResult['decision']> {
  return { counts: Object.fromEntries(counts.map((count, i) => [`solution_${i + 1}`, count])),
    eligible_reviewer_ids: reviewerIds(...eligible), valid_vote_count: valid, minimum_participants: minimum,
    winner_element_id: winner === null ? null : `solution_${winner}`,
    reason, status: reason === 'awaiting_reviewers' ? 'pending' : winner === null ? 'no_decision' : 'selected',
    abstained_reviewer_ids: reviewerIds(...abstained), missing_reviewer_ids: reviewerIds(...missing),
    closure_reason: missing.length ? null : 'all_responses' }
}
function scenario(id: string, label: string, description: string, setup: RunConfig, specs: ReviewSpec[],
  ballot: RunResult['decision'], failedSolutions: number[] = []): OfflineScenario {
  const solutions: Output[] = setup.solutions.map((item, i) => ({ ...item,
    ...(failedSolutions.includes(i + 1) ? { status: 'failed', error: 'Simulated answer generation failed.' }
      : { status: 'completed', text: texts[i] }) }))
  return { id, label, description, config: setup, result: {
    id: `offline-${id}`, config: setup, solutions, reviews: reviews(specs),
    winner: solutions.find(item => item.id === ballot?.winner_element_id) ?? null,
    status: ballot === null ? 'failed' : ballot.status === 'pending' ? 'incomplete' : ballot.status,
    reason: ballot?.reason ?? 'Fewer than two solution agents returned an answer', decision: ballot,
  } }
}
export const offlineScenarios: OfflineScenario[] = [
  scenario('plurality', 'Plurality: below half', 'Answer 2 wins with 2 of 5 valid choices; every reviewer chooses.',
    config('plurality', 4, 5), [2, 2, 1, 3, 4], decision([1, 2, 1, 1], [1, 2, 3, 4, 5], 5, 5, 2)),
  scenario('majority', 'Majority: abstention', 'Answer 2 wins with 2 of 3 cast votes; one reviewer abstains.',
    config('majority', 3, 4, { ratio: 0.5 }), [2, 2, 1, 'abstained'], decision([1, 2, 0], [1, 2, 3, 4], 3, 1, 2, 'threshold_met', [4])),
  scenario('absolute', 'Absolute majority: abstention', 'Answer 2 wins with 3 of 4 eligible reviewers, including one abstention.',
    config('absolute_majority', 3, 4, { ratio: 0.5 }), [2, 2, 2, 'abstained'], decision([0, 3, 0], [1, 2, 3, 4], 3, 1, 2, 'threshold_met', [4])),
  scenario('absolute-boundary', 'Absolute majority: threshold unmet', 'The same 2 of 3 cast votes are only 2 of 4 eligible reviewers; exactly 50% fails.',
    config('absolute_majority', 3, 4, { ratio: 0.5 }), [2, 2, 1, 'abstained'], decision([1, 2, 0], [1, 2, 3, 4], 3, 1, null, 'threshold_not_met', [4])),
  scenario('majority-boundary', 'Majority: exactly at threshold', 'Answer 2 receives exactly 75% of cast votes; the strict threshold is not exceeded.',
    config('majority', 2, 4, { ratio: 0.75 }), [2, 2, 2, 1], decision([1, 3], [1, 2, 3, 4], 4, 1, null, 'threshold_not_met')),
  scenario('unanimity', 'Majority: 100% unanimity', 'All 2 cast votes select Answer 2 at 100%; an abstention is excluded.',
    config('majority', 3, 3, { ratio: 1 }), [2, 2, 'abstained'], decision([0, 2, 0], [1, 2, 3], 2, 1, 2, 'threshold_met', [3])),
  scenario('absolute-unanimity', 'Absolute majority: 100% unanimity', 'All 3 eligible reviewers select Answer 2, satisfying the 100% exception.',
    config('absolute_majority', 3, 3, { ratio: 1 }), [2, 2, 2], decision([0, 3, 0], [1, 2, 3], 3, 1, 2)),
  scenario('leader', 'Leader: advisory disagreement', 'Reviewer 2 selects Answer 2; both advisory reviewers prefer Answer 1.',
    config('leader_driven', 3, 3, { leaderId: 'reviewer_2' }), [1, 2, 1], decision([0, 1, 0], [2], 1, 1, 2, 'leader_choice')),
  scenario('leader-missing', 'Leader: invalid choice', 'The leader returns an invalid choice; advisory votes do not select a winner.',
    config('leader_driven', 3, 3, { leaderId: 'reviewer_2' }), [1, 'invalid', 1], decision([0, 0, 0], [2], 0, 1, null, 'awaiting_reviewers', [], [2])),
  scenario('tie', 'Tie: no winner', 'Both answers receive one vote; full plurality quorum cannot break a tie.',
    config('plurality', 2, 2), [1, 2], decision([1, 1], [1, 2], 2, 2, null, 'tie')),
  scenario('participation', 'Plurality: insufficient participation', 'Three valid choices and one abstention fail the explicit quorum of four.',
    config('plurality', 3, 4), [2, 2, 1, 'abstained'], decision([1, 2, 0], [1, 2, 3, 4], 3, 4, null, 'insufficient_participation', [4])),
  scenario('missing', 'Reviews: invalid and failed', 'Invalid and failed reviews remain missing; a separate abstention is recorded.',
    config('majority', 3, 5, { ratio: 0.5 }), [2, 2, 'invalid', 'failed', 'abstained'], decision([0, 2, 0], [1, 2, 3, 4, 5], 2, 1, null, 'awaiting_reviewers', [5], [3, 4])),
  scenario('all-abstain', 'Majority: no valid choices', 'All reviewers abstain; the minimum of one valid choice is not met.',
    config('majority', 2, 2, { ratio: 0.5 }), ['abstained', 'abstained'], decision([0, 0], [1, 2], 0, 1, null, 'insufficient_participation', [1, 2])),
  scenario('partial', 'Generation: partial failure', 'Answer 1 fails; Answer 2 wins among the two successful answers.',
    config('plurality', 3, 1), [2], { ...decision([0, 1, 0], [1], 1, 1, 2), counts: { solution_2: 1, solution_3: 0 } }, [1]),
  scenario('generation-failed', 'Generation: too few answers', 'Only one answer succeeds; reviews and governance do not run.',
    config('plurality', 2, 3), [], null, [1]),
  { id: 'connection-error', label: 'Connection: simulated error', description: 'Disconnect a demo provider and load models to see a local connection error.',
    config: config('plurality', 2, 3), result: null, connectionError: 'Simulated connection error: demo models are unavailable.',
    requestError: 'Simulated connection error: demo models are unavailable.' },
  { id: 'request-error', label: 'Run: simulated request error', description: 'Run the preset to see a request error after a short loading state.',
    config: config('plurality', 2, 3), result: null, requestError: 'Simulated request error: the demo run could not complete.' },
]
export const defaultOfflineScenario = offlineScenarios[0]
export const offlineEnabled = (search: string) => new URLSearchParams(search).get('offline') === '1'

// Compare every setup field that the UI can send. No arbitrary edited prompt,
// agent assignment, threshold or policy can be paired with an unrelated result.
export function matchesOfflineConfig(actual: RunConfig, expected: RunConfig): boolean {
  const normalize = (value: RunConfig) => JSON.stringify([
    value.schemaVersion, value.prompt, value.criteria, value.strategy, value.ratio ?? null, value.leaderId ?? null,
    value.solutions.map(item => [item.id, item.provider, item.model]),
    value.reviewers.map(item => [item.id, item.provider, item.model]),
  ])
  return normalize(actual) === normalize(expected)
}
