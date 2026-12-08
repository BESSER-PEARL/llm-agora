import { LoaderCircle, Play, ShieldCheck } from 'lucide-react'

export default function RunActions({ busy, running, pending, reviewOnlyRunning, canReviewOnly, onReviewOnly, runDisabled }: {
  busy: boolean; running: boolean; pending: boolean; reviewOnlyRunning: boolean;
  canReviewOnly: boolean; onReviewOnly: () => void; runDisabled?: boolean;
}) {
  return <div className="run-actions">
    <button data-guide="run" className="primary-button" type="submit" disabled={busy || runDisabled} title="Generate new answers and run reviews">
      {running && !reviewOnlyRunning ? <LoaderCircle className="spin" size={17} /> : <Play size={16} />}
      {pending ? 'Waiting for decision' : running && !reviewOnlyRunning ? 'Running' : 'Run'}
    </button>
    {canReviewOnly && <button className="primary-button" type="button" disabled={busy}
      title="Use saved answers and the current reviewer selections; do not regenerate answers" onClick={onReviewOnly}>
      {reviewOnlyRunning ? <LoaderCircle className="spin" size={17} /> : <ShieldCheck size={16} />}
      {reviewOnlyRunning ? 'Running reviews…' : 'Run reviews only'}
    </button>}
  </div>
}
