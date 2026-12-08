import { useLayoutEffect, useRef } from 'react'

const steps = [
  { target: 'provider', title: 'Connect a provider', description: 'Connect a provider to make its models available for solutions and reviews. Open Connections to choose a provider and add its API key if required.' },
  { target: 'prompt', title: 'Write your prompt', description: 'Enter the question or task you want every solution model to answer.' },
  { target: 'criteria', title: 'Set review criteria', description: 'Optionally tell reviewers what to look for when comparing answers. Leave this blank to use the default criteria.' },
  { target: 'models', title: 'Choose your models', description: 'Assign models to Solutions to generate answers and to Reviewers to compare them. You can also change the number of agents in each group.' },
  { target: 'governance', title: 'Choose how to decide', description: 'Select a governance preset or upload a governance DSL file to define how reviewer decisions are combined.' },
  { target: 'run', title: 'Run your setup', description: 'Once your setup is ready, click Run to generate answers, review them, and apply the governance rule.' },
] as const

const storageKey = 'llm-agora-setup-guide-seen'
let seenInThisPage = false

export function isSetupGuideRunStep(index: number) {
  return steps[index]?.target === 'run'
}

export function hasSeenSetupGuide() {
  try { return seenInThisPage || localStorage.getItem(storageKey) === '1' } catch { return seenInThisPage }
}

export function markSetupGuideSeen() {
  seenInThisPage = true
  try { localStorage.setItem(storageKey, '1') } catch { /* Storage can be disabled. */ }
}

export default function SetupGuide({ index, onChange, onFinish, onConnections }: {
  index: number
  onChange: (index: number) => void
  onFinish: () => void
  onConnections: () => void
}) {
  const step = steps[index]
  const overlay = useRef<HTMLDivElement>(null)
  const card = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const spotlight = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const guide = overlay.current!
    const app = guide.parentElement!
    const target = app.querySelector<HTMLElement>(`[data-guide="${step.target}"]`)!
    const panel = card.current!
    const hole = spotlight.current!
    const gap = 12
    const padding = 5
    const inactive = new Set<HTMLElement>()

    // Keep the spotlighted controls and the tour navigation available to mouse and keyboard users.
    function disableOutsideControls() {
      for (let branch = target; branch !== app; branch = branch.parentElement!) {
        for (const sibling of branch.parentElement!.children) {
          if (sibling === branch || sibling === guide || sibling instanceof HTMLDialogElement ||
            !(sibling instanceof HTMLElement) || sibling.inert) continue
          sibling.inert = true
          inactive.add(sibling)
        }
      }
    }

    function position() {
      const { clientWidth: width, clientHeight: height } = document.documentElement
      const rect = target.getBoundingClientRect()
      const left = Math.max(0, rect.left - padding)
      const right = Math.min(width, rect.right + padding)
      const top = Math.min(height, Math.max(0, rect.top - padding))
      const bottom = Math.max(0, Math.min(height, rect.bottom + padding))
      Object.assign(hole.style, {
        left: `${left}px`, top: `${top}px`,
        width: `${Math.max(0, right - left)}px`, height: `${Math.max(0, bottom - top)}px`,
      })

      const panelHeight = panel.offsetHeight
      const panelWidth = panel.offsetWidth
      const above = top - gap - panelHeight
      const below = bottom + gap
      const fitsBelow = below + panelHeight + gap <= height
      const panelTop = fitsBelow ? below : above >= gap ? above : height - panelHeight - gap
      const panelLeft = Math.min(Math.max(gap, left), width - panelWidth - gap)
      Object.assign(panel.style, { top: `${Math.max(gap, panelTop)}px`, left: `${panelLeft}px` })
    }

    disableOutsideControls()
    // Reserve room below the target on short screens, including when both model groups stack.
    const rect = target.getBoundingClientRect()
    const height = document.documentElement.clientHeight
    if (rect.top < gap || rect.bottom > height - gap ||
      (rect.top < panel.offsetHeight + gap * 2 && rect.bottom + panel.offsetHeight + gap * 2 > height)) {
      window.scrollBy({ top: rect.top - gap * 2, behavior: 'instant' })
    }
    position()
    heading.current?.focus({ preventScroll: true })
    const observer = new ResizeObserver(position)
    observer.observe(target)
    observer.observe(panel)
    observer.observe(guide)
    const mutationObserver = new MutationObserver(() => {
      disableOutsideControls()
      position()
    })
    mutationObserver.observe(app, { childList: true, subtree: true })
    window.addEventListener('scroll', position)
    return () => {
      for (const element of inactive) element.inert = false
      mutationObserver.disconnect()
      observer.disconnect()
      window.removeEventListener('scroll', position)
    }
  }, [step])

  return <div ref={overlay} className="setup-guide">
    <div ref={spotlight} className="setup-guide-spotlight" aria-hidden="true" />
    <div ref={card} className="setup-guide-card" role="region" aria-labelledby="setup-guide-title" aria-describedby="setup-guide-description">
      <p className="setup-guide-progress">How to use LLM Agora · {index + 1} of {steps.length}</p>
      <h2 id="setup-guide-title" ref={heading} tabIndex={-1}>{step.title}</h2>
      <p id="setup-guide-description">{step.description}</p>
      {step.target === 'provider' && <button className="plain-button" type="button" onClick={onConnections}>Open Connections</button>}
      <div className="setup-guide-actions">
        <button className="plain-button" type="button" onClick={onFinish}>Skip tour</button>
        {index > 0 && <button className="plain-button" type="button" onClick={() => onChange(index - 1)}>Back</button>}
        {index === steps.length - 1
          ? <button className="primary-button" type="button" onClick={onFinish}>Finish</button>
          : <button className="primary-button" type="button" onClick={() => onChange(index + 1)}>Next</button>}
      </div>
    </div>
  </div>
}
