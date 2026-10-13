import type { RunResult } from './run'

export const outputName = (id: string) => id.replace('solution_', 'Answer ').replace('reviewer_', 'Reviewer ')
export const voteLabel = (count: number) => `${count} ${count === 1 ? 'vote' : 'votes'}`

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
  const absolute = result.config.strategy === 'absolute_majority'
  const total = absolute ? decision.eligible_reviewer_ids.length : decision.valid_vote_count
  const denominator = absolute ? 'eligible reviewers' : 'valid votes'
  const ratio = result.config.ratio ?? 0.5
  if (ratio === 1) return `${name} ${absolute ? 'was selected by' : 'received'} all ${total} ${denominator}, satisfying the 100% threshold.`
  const threshold = (ratio * 100).toLocaleString('en', { maximumSignificantDigits: 15 })
  return `${name} won with ${count} of ${total} ${denominator}, exceeding the ${threshold}% ${absolute ? 'absolute majority' : 'majority'} threshold.`
}
