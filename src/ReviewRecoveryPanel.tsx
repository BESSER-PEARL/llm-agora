import { useState, type FormEvent } from 'react'
import { resizeAgents, type AgentConfig, type Model, type RunResult } from './run'
import type { Connection } from './api'

export default function ReviewRecoveryPanel({ result, models, providers, busy, onConnections, onRerun }: {
  result: RunResult; models: Model[]; providers: Connection[]; busy: boolean;
  onConnections: () => void; onRerun: (reviewers: AgentConfig[]) => void;
}) {
  const [agents, setAgents] = useState(() => result.config.reviewers.map(agent => ({
    id: agent.id, modelId: `${agent.provider}:${agent.model}`,
  })))
  const [error, setError] = useState('')
  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const reviewers: AgentConfig[] = []
    for (const agent of agents) {
      const model = models.find(item => item.id === agent.modelId)
      if (!model) { setError('Choose a connected model for every reviewer.'); return }
      reviewers.push({ id: agent.id, provider: model.provider, model: model.model })
    }
    if (result.config.strategy === 'leader_driven' && !reviewers.some(agent => agent.id === result.config.leaderId)) {
      setError('Keep the designated leader in the reviewer panel.'); return
    }
    setError('')
    onRerun(reviewers)
  }
  return <section className="review-recovery" aria-labelledby="review-recovery-title">
    <h3 id="review-recovery-title">Reconfigure and rerun reviews</h3>
    <p>Your generated answers are saved. Choose available reviewer models or update connections, then run a new review round. All reviewers in this panel will review the same answers; solution agents will not run again.</p>
    <p className="policy-help">The original prompt, criteria, and governance rule stay fixed. Saved answers expire after 15 minutes and are lost if the backend restarts. Reviewer calls may incur provider charges.</p>
    {result.config.strategy === 'leader_driven' && <p>Designated leader: {result.config.leaderId}</p>}
    <button type="button" className="plain-button" disabled={busy} onClick={onConnections}>Manage reviewer connections</button>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        <legend>New reviewer panel</legend>
        <label htmlFor="recovery-reviewer-count">Reviewers</label>
        <select id="recovery-reviewer-count" value={agents.length} onChange={event => {
          setAgents(current => resizeAgents(current, Number(event.target.value), 'reviewer', models)); setError('')
        }}>
          {[1, 2, 3, 4, 5, 6, 7, 8, 9].map(count => <option key={count}>{count}</option>)}
        </select>
        <div className="agent-list">{agents.map((agent, index) => <div className="agent-row" key={agent.id}>
          <label htmlFor={`recovery-${agent.id}`}>Reviewer {index + 1}</label>
          <select id={`recovery-${agent.id}`} value={models.some(model => model.id === agent.modelId) ? agent.modelId : ''}
            onChange={event => { setAgents(current => current.map(item => item.id === agent.id ? { ...item, modelId: event.target.value } : item)); setError('') }}>
            <option value="" disabled>Choose a connected model</option>
            {providers.map(provider => <optgroup key={provider.id} label={provider.name}>
              {models.filter(model => model.provider === provider.id).map(model => <option key={model.id} value={model.id}>{model.name}</option>)}
            </optgroup>)}
          </select>
        </div>)}</div>
        {error && <p className="error-text" role="alert">{error}</p>}
        <button className="primary-button" type="submit">{busy ? 'Running reviews…' : 'Rerun reviews only'}</button>
      </fieldset>
    </form>
  </section>
}
