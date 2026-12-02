import type { Provider, RunResult } from './run'
import { outputName } from './result'

export default function ReviewerList({ result, providers }: {
  result: RunResult
  providers: { id: Provider; name: string }[]
}) {
  const leaderDriven = result.config.strategy === 'leader_driven'
  const leaderId = result.decision?.eligible_reviewer_ids[0] ?? result.config.leaderId
  if (result.reviews.length === 0) return <p className="empty-result">No reviewer responses are available.</p>

  return <div className="output-list">{result.reviews.map(review => {
    const advisory = result.config.strategy === 'imported' && result.decision &&
      !result.decision.eligible_reviewer_ids.includes(review.id)
    const choice = review.status === 'voted' && review.candidateId ? outputName(review.candidateId)
      : review.status === 'abstained' ? 'Abstained' : review.status === 'invalid' ? 'Invalid response'
        : review.status === 'failed' ? 'Review failed' : 'No valid choice'
    const missing = result.decision?.missing_reviewer_ids.includes(review.id)
    return <article className="review-item" key={review.id}>
      <div className="item-heading"><div><strong>{outputName(review.id)}{(leaderDriven || advisory) && <span className="reviewer-role">{leaderDriven && review.id === leaderId ? 'Leader' : 'Advisory'}</span>}</strong>
        <span>{providers.find(provider => provider.id === review.provider)?.name ?? review.provider}: {review.model}</span></div>
        <span className="review-choice">{choice}{missing && <span className="review-missing">Missing from ballot</span>}</span></div>
      {(review.rationale || review.error) && <p>{review.rationale ?? review.error}</p>}
    </article>
  })}</div>
}
