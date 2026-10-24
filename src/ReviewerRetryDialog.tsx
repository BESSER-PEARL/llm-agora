import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'

export default function ReviewerRetryDialog({ count, onDecision }: {
  count: number
  onDecision: (retry: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const continueButton = useRef<HTMLButtonElement>(null)
  const reviewers = `${count} ${count === 1 ? 'reviewer' : 'reviewers'}`

  useEffect(() => {
    const current = dialog.current
    if (current && !current.open) {
      current.returnValue = ''
      current.showModal()
      continueButton.current?.focus()
    }
  }, [])

  return <dialog ref={dialog} className="connection-dialog reviewer-retry-dialog"
    aria-labelledby="reviewer-retry-title" aria-describedby="reviewer-retry-description"
    onClose={(event) => onDecision(event.currentTarget.returnValue === 'retry')}
    onCancel={(event) => { event.preventDefault(); event.currentTarget.close('continue') }}>
    <div className="dialog-header">
      <h2 id="reviewer-retry-title">Retry reviewer responses?</h2>
      <button type="button" className="icon-button" title="Close retry confirmation" aria-label="Close retry confirmation"
        onClick={() => dialog.current?.close('continue')}><X size={19} /></button>
    </div>
    <p id="reviewer-retry-description">{reviewers} returned {count === 1 ? 'an answer' : 'answers'} that could not be validated. Would you like to ask them to try again using the required format?</p>
    <form method="dialog" className="dialog-actions">
      <button type="submit" className="primary-button" value="retry">Retry {reviewers}</button>
      <button ref={continueButton} type="submit" className="plain-button" value="continue" autoFocus>Continue without retry</button>
    </form>
  </dialog>
}
