import type { RunResult } from './run'
import { outputName } from './result'

export default function PartialDecision({ result }: { result: RunResult }) {
  const partial = result.partialDecision
  if (!partial) return null
  const reasons: Record<string, string> = {
    tie: 'The available votes are tied; no provisional answer is selected.',
    threshold_not_met: 'The available votes do not meet the configured threshold.',
    insufficient_participation: result.config.strategy === 'leader_driven'
      ? 'The designated leader has not supplied a valid choice. Advisory reviews cannot select an answer.'
      : 'No valid choices are available yet, so no provisional answer can be selected.',
  }
  return <section className="partial-decision" aria-labelledby="partial-decision-title">
    <h3 id="partial-decision-title">Partial decision{partial.winner ? ` — ${outputName(partial.winner.id)}` : ' — no answer selected yet'}</h3>
    <p>This decision is partial because the review process is incomplete. It is based on {partial.validVoteCount} valid {partial.validVoteCount === 1 ? 'choice' : 'choices'} and may change when reviews are rerun.</p>
    <p>Missing reviews: {partial.missingReviewerIds.map(outputName).join(', ')}.</p>
    {partial.winner
      ? <article className="answer-item"><strong>Provisional answer</strong><p className="answer-text">{partial.winner.text}</p></article>
      : <p>{reasons[partial.reason] ?? `No provisional selection: ${partial.reason}.`}</p>}
    <table><thead><tr><th scope="col">Answer</th><th scope="col">Votes received</th></tr></thead><tbody>
      {Object.entries(partial.counts).map(([id, count]) => <tr key={id}><td>{outputName(id)}</td><td>{count}</td></tr>)}
    </tbody></table>
    <p className="policy-help">{result.config.strategy === 'plurality'
      ? 'This provisional plurality uses the votes received so far. Full participation is still required for a final decision.'
      : result.config.strategy === 'absolute_majority'
      ? 'The threshold still uses all eligible reviewers, including missing reviews and abstentions.'
      : result.config.strategy === 'majority'
      ? 'The threshold uses valid choices received so far, excluding abstentions.'
      : 'Only the designated leader can select an answer.'}</p>
  </section>
}
