import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, Clipboard } from 'lucide-react'
import type { Output, Provider, RunResult } from './run'
import { explainWinner, outputName, voteLabel } from './result'

export default function WinnerPage({ result, providers, onBack }: {
  result: RunResult
  providers: { id: Provider; name: string }[]
  onBack: () => void
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  const [copied, setCopied] = useState('')
  const [copyError, setCopyError] = useState('')
  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
    return () => { if (copyTimer.current) clearTimeout(copyTimer.current) }
  }, [])
  if (!result.winner) return null
  const winner = result.winner
  const leaderDriven = result.config.strategy === 'leader_driven'
  const leaderId = result.decision?.eligible_reviewer_ids[0] ?? result.config.leaderId
  const leaderReview = leaderDriven ? result.reviews.find(review => review.id === leaderId && review.candidateId === winner.id) : undefined
  const alternatives = result.solutions.filter(output => output.id !== winner.id && output.status === 'completed')
  const unavailable = result.solutions.filter(output => output.status === 'failed')
  const modelName = (output: Output) => `${providers.find(provider => provider.id === output.provider)?.name ?? output.provider}: ${output.model}`

  async function copy(output: Output) {
    setCopyError('')
    setCopied('')
    if (copyTimer.current) clearTimeout(copyTimer.current)
    try {
      await navigator.clipboard.writeText(output.text ?? '')
      setCopied(output.id)
      copyTimer.current = setTimeout(() => setCopied(''), 1800)
    } catch { setCopyError('Could not copy the answer. Please select and copy the text.') }
  }
  const copyButton = (output: Output) => <button className="icon-button" type="button" title="Copy answer"
    aria-label={`Copy ${outputName(output.id)}`} onClick={() => copy(output)}>
    {copied === output.id ? <Check size={17} /> : <Clipboard size={17} />}
  </button>

  return <section className="winner-page" aria-labelledby="winner-title">
    <button type="button" className="plain-button result-back" onClick={onBack}><ArrowLeft size={16} /> Back to setup</button>
    <div className="winner-heading"><h2 id="winner-title" ref={heading} tabIndex={-1}>Selected answer</h2>
      <p className="winner-explanation">{explainWinner(result)}</p></div>
    <article className="answer-item winning-answer" aria-label={outputName(winner.id)}>
      <div className="item-heading"><div><strong>{outputName(winner.id)}</strong><span>{modelName(winner)}</span></div>{copyButton(winner)}</div>
      <p className="answer-text">{winner.text}</p>
    </article>
    <p className="sr-only" role="status">{copied ? `${outputName(copied)} copied.` : ''}</p>
    {copyError && <p className="error-text" role="alert">{copyError}</p>}
    {leaderReview?.rationale && <blockquote className="leader-rationale"><p>{leaderReview.rationale}</p>
      <footer>{outputName(leaderReview.id)} · Leader</footer></blockquote>}

    {alternatives.length > 0 && <section className="other-answers" aria-labelledby="other-answers-title">
      <h3 id="other-answers-title">Other answers <span>({alternatives.length})</span></h3>
      <div className="alternative-list">{alternatives.map(output => <details className="alternative-answer" key={output.id}>
        <summary><span className="alternative-identity"><strong>{outputName(output.id)}</strong><span>{modelName(output)}</span></span>
          <span className="alternative-votes">{leaderDriven ? 'Not selected by leader' : voteLabel(result.decision?.counts[output.id] ?? 0)}</span></summary>
        <div className="alternative-body"><div className="alternative-copy">{copyButton(output)}</div><p className="answer-text">{output.text}</p></div>
      </details>)}</div>
    </section>}

    <details className="result-disclosure reviewer-details"><summary>Reviewer choices ({result.reviews.length})</summary>
      <div className="output-list">{result.reviews.map(review => <article className="review-item" key={review.id}>
        <div className="item-heading"><div><strong>{outputName(review.id)}{leaderDriven && <span className="reviewer-role">{review.id === leaderId ? 'Leader' : 'Advisory'}</span>}</strong>
          <span>{modelName(review)}</span></div><span className="review-choice">{review.candidateId ? outputName(review.candidateId)
            : review.status === 'abstained' ? 'Abstained' : review.status === 'invalid' ? 'Invalid choice' : 'Review failed'}</span></div>
        <p>{review.rationale ?? review.error}</p>
      </article>)}</div>
    </details>
    {unavailable.length > 0 && <details className="result-disclosure"><summary>Unavailable answers ({unavailable.length})</summary>
      <div className="output-list">{unavailable.map(output => <article className="answer-item" key={output.id}>
        <div className="item-heading"><div><strong>{outputName(output.id)}</strong><span>{modelName(output)}</span></div></div>
        <p className="error-text">{output.error}</p>
      </article>)}</div>
    </details>}
    <details className="result-disclosure prompt-context"><summary>Prompt and review criteria</summary>
      <h3>Your prompt</h3><p>{result.config.prompt}</p>
      {result.config.criteria && <><h3>Review criteria</h3><p>{result.config.criteria}</p></>}
      {!result.config.criteria && <p className="context-note">Reviewed for accuracy, feasibility, relevant detail, and uncertainty.</p>}
    </details>
  </section>
}
