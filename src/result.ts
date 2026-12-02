import type { RunResult } from './run'

export const outputName = (id: string) => id.replace('solution_', 'Answer ').replace('reviewer_', 'Reviewer ')
export const voteLabel = (count: number) => `${count} ${count === 1 ? 'vote' : 'votes'}`

type OutcomeDescription = { title: string; label: string; explanation: string; announcement: string }
const outcome = (title: string, label: string, explanation: string): OutcomeDescription =>
  ({ title, label, explanation, announcement: `${title}. ${explanation}` })

// Explain the reported lifecycle and engine reason without deriving a decision
// from the displayed reviews or vote counts.
export function describeOutcome(result: RunResult): OutcomeDescription {
  if (result.status === 'awaiting_review_confirmation') {
    return outcome('Awaiting reviewer decision', 'Awaiting confirmation',
      'Choose whether to retry the invalid reviews before the final governance evaluation.')
  }
  if (result.status === 'failed') {
    return outcome('Answer generation failed', 'Failed',
      'Fewer than two solution agents returned an answer. Reviews and governance evaluation were not run.')
  }
  if (result.status === 'selected' && result.winner) {
    return outcome('Selected answer', 'Selected', explainWinner(result))
  }
  if (result.partialDecision?.winner) {
    const partial = result.partialDecision
    const winner = partial.winner!
    return outcome(`${outputName(winner.id)} wins — partial decision`, 'Partial decision',
      `${outputName(winner.id)} wins on the reviews received so far with ${partial.counts[winner.id]} of ${partial.validVoteCount} valid choices. This decision is partial because ${partial.missingReviewerIds.length} ${partial.missingReviewerIds.length === 1 ? 'review is' : 'reviews are'} missing.${result.reviewRecovery ? ' You can change reviewers and choose Run reviews only to reuse the saved answers.' : ''}`)
  }

  const decision = result.decision
  const leaderId = result.config.strategy === 'leader_driven'
    ? decision?.eligible_reviewer_ids[0] ?? result.config.leaderId : undefined
  if (result.status === 'incomplete' || decision?.status === 'pending') {
    const missingLeader = leaderId && decision?.missing_reviewer_ids.includes(leaderId)
    const nextStep = result.reviewRecovery
      ? 'You can reconfigure reviewers and rerun reviews using the saved answers.'
      : 'This run will collect no further reviews.'
    return outcome('Review incomplete', 'Incomplete', missingLeader
      ? `${outputName(leaderId)}, the designated leader, has no validated review. Advisory reviews cannot select an answer. The Governance Decision Engine remains pending. ${nextStep}`
      : `The Governance Decision Engine remains pending because eligible reviews are missing. ${nextStep}`)
  }
  if (result.status === 'no_decision') {
    const reason = decision?.reason ?? result.reason
    if (reason === 'tie') return outcome('No answer selected', 'Tie', 'The highest engine vote count is tied.')
    if (reason === 'threshold_not_met') return outcome('No answer selected', 'Threshold not met',
      'No answer met the configured vote-share threshold.')
    if (reason === 'insufficient_participation') {
      const abstainingLeader = leaderId && decision?.abstained_reviewer_ids.includes(leaderId)
      return outcome('No answer selected', 'Insufficient participation', abstainingLeader
        ? `${outputName(leaderId)}, the designated leader, explicitly abstained. Advisory reviews cannot select an answer.`
        : "The engine's minimum participation requirement was not met.")
    }
    return outcome('No answer selected', 'No decision',
      `The Governance Decision Engine did not select an answer. Engine reason: ${reason || 'not reported'}.`)
  }
  return outcome('Outcome unavailable', 'Unknown outcome',
    `The run reported an unrecognized outcome: ${result.status || 'not reported'}. Inspect the engine details for its reported status and reason.`)
}

export function describeClosure(decision: NonNullable<RunResult['decision']>): string {
  if (decision.closure_reason === 'all_responses') return 'All eligible reviewers responded'
  if (decision.closure_reason === 'deadline') return 'Ballot closed at its deadline'
  if (decision.closure_reason) return `Engine closure: ${decision.closure_reason}`
  return decision.status === 'pending' ? 'Ballot pending' : 'Closure not reported'
}

// Describe the engine's selected outcome; never choose or re-tally a winner here.
export function explainWinner(result: RunResult): string {
  if (!result.winner) return ''
  const name = outputName(result.winner.id)
  const decision = result.decision
  if (!decision) return `${name} was selected.`
  const count = decision.counts[result.winner.id]
  if (result.config.strategy === 'leader_driven') {
    const leaderId = decision.eligible_reviewer_ids[0] ?? result.config.leaderId
    return `${leaderId ? outputName(leaderId) : 'The designated leader'} selected ${name}. Other reviews were advisory.`
  }
  if (result.config.strategy === 'plurality') {
    return `${name} received the most votes: ${count} of ${decision.valid_vote_count}.`
  }
  if (result.config.strategy === 'imported') {
    const policy = decision.policy_id ? ` ${decision.policy_id}` : ''
    return `${name} was selected under the imported policy${policy}. It received ${count} of ${decision.valid_vote_count} valid votes.`
  }
  const absolute = result.config.strategy === 'absolute_majority'
  const total = absolute ? decision.eligible_reviewer_ids.length : decision.valid_vote_count
  const denominator = absolute ? 'eligible reviewers' : 'valid votes'
  const ratio = result.config.ratio ?? 0.5
  if (ratio === 1) return `${name} ${absolute ? 'was selected by' : 'received'} all ${total} ${denominator}, satisfying the 100% threshold.`
  const threshold = (ratio * 100).toLocaleString('en', { maximumSignificantDigits: 15 })
  return `${name} won with ${count} of ${total} ${denominator}, exceeding the ${threshold}% ${absolute ? 'absolute majority' : 'majority'} threshold.`
}
