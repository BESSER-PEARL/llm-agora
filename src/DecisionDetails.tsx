import type { RunResult } from './run'
import { describeClosure, outputName } from './result'

export default function DecisionDetails({ result }: { result: RunResult }) {
  const decision = result.decision
  if (!decision) return null
  const reviewerNames = (ids: string[]) => ids.length ? ids.map(outputName).join(', ') : 'None'

  return <div className="decision-overview">
    <div className="decision-summary"><span>{decision.valid_vote_count} valid choices / minimum {decision.minimum_participants}</span>
      <span>{describeClosure(decision)}</span></div>
    {result.config.strategy === 'imported' && <p className="ballot-note">Imported policy {decision.policy_id}</p>}
    <dl className="ballot-participation">
      <div><dt>Missing reviews</dt><dd>{reviewerNames(decision.missing_reviewer_ids)}</dd></div>
      <div><dt>Abstentions</dt><dd>{reviewerNames(decision.abstained_reviewer_ids)}</dd></div>
    </dl>
    {result.config.strategy === 'leader_driven' && <p className="ballot-note">Only the leader participates in this ballot; other reviews are advisory.</p>}
    <details className="decision-details"><summary>Decision details</summary>
      <table><thead><tr><th scope="col">Answer</th><th scope="col">Votes</th></tr></thead><tbody>
        {Object.entries(decision.counts).map(([id, count]) => <tr key={id}><td>{outputName(id)}</td><td>{count}</td></tr>)}
      </tbody></table>
    </details>
  </div>
}
