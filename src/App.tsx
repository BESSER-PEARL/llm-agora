import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, Clipboard, KeyRound, LoaderCircle, MessagesSquare, Moon, ShieldCheck, Sun, X } from 'lucide-react'
import { buildConfig, buildReviewers, resizeAgents, type Agent, type AgentConfig, type Model, type Output, type Provider, type RunResult, type Strategy } from './run'
import WinnerPage from './WinnerPage'
import ReviewerRetryDialog from './ReviewerRetryDialog'
import RunActions from './RunActions'
import SetupGuide, { hasSeenSetupGuide, isSetupGuideRunStep, markSetupGuideSeen } from './SetupGuide'
import ReviewerList from './ReviewerList'
import DecisionDetails from './DecisionDetails'
import PartialDecision from './PartialDecision'
import { describeOutcome, outputName } from './result'
import { createApiClient, initialProviders, offlineProviders, type Connection, type ValidatedGovernance } from './api'
import { hasModelCatalog } from './modelCatalog'
import { defaultOfflineScenario, offlineEnabled, offlineModels, offlineScenarios, type OfflineScenario } from './offline'
const defaultCriteria = 'Choose the answer that best addresses the question. Assess accuracy, feasibility, relevant detail, and uncertainty. Explain your choice.'
const presetAgents = (agents: OfflineScenario['config']['solutions']): Agent[] => agents.map(({ id, provider, model }) => ({ id, modelId: `${provider}:${model}` }))
const presetModels = () => structuredClone(offlineModels.filter(model => model.provider === 'openai'))
const maxPolicyBytes = 32_768
const localProviderSetup = [
  { id: 'ollama', name: 'Ollama', instructions: 'To use Ollama on your machine, run the web app locally.' },
  { id: 'litellm', name: 'LiteLLM', instructions: 'To use your own LiteLLM gateway, run the web app locally and configure it to connect to your gateway.' },
]
const providersBeforeHealthCheck = initialProviders.filter(item => !localProviderSetup.some(local => local.id === item.id))
const localProviderSetupUrl = 'https://github.com/BESSER-PEARL/llm-agora/blob/main/README.md#connect-ollama-or-litellm'

function groupModels(models: Model[], providers: Connection[]) {
  return providers.map(provider => ({ provider, models: models.filter(model => model.provider === provider.id) }))
    .filter(group => group.models.length > 0)
}

type PolicyFile = { name: string; source: string; policy: ValidatedGovernance }

function App() {
  const [offline] = useState(() => offlineEnabled(window.location.search))
  const [guideStep, setGuideStep] = useState<number | null>(() => offline || hasSeenSetupGuide() ? null : 0)
  const [guideInConnections, setGuideInConnections] = useState(false)
  const [scenario, setScenario] = useState(defaultOfflineScenario)
  const scenarioRef = useRef(scenario)
  const [api] = useState(() => createApiClient(offline, () => scenarioRef.current))
  const [theme, setTheme] = useState<'light' | 'dark'>(() => document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light')
  const [prompt, setPrompt] = useState(offline ? scenario.config.prompt : '')
  const [criteria, setCriteria] = useState(offline ? scenario.config.criteria : '')
  const [models, setModels] = useState<Model[]>(() => offline ? presetModels() : [])
  const connectedModels = useRef(models)
  const [solutions, setSolutions] = useState<Agent[]>(() => offline ? presetAgents(scenario.config.solutions) : resizeAgents([], 2, 'solution', []))
  const [reviewers, setReviewers] = useState<Agent[]>(() => offline ? presetAgents(scenario.config.reviewers) : resizeAgents([], 3, 'reviewer', []))
  const [strategy, setStrategy] = useState<Strategy>('plurality')
  const [policyFile, setPolicyFile] = useState<PolicyFile | null>(null)
  const [policyImportError, setPolicyImportError] = useState('')
  const policySelection = useRef(0)
  const policyFileInput = useRef<HTMLInputElement>(null)
  const policySetupError = !policyFile ? ''
    : solutions.length !== policyFile.policy.solutionCount ? `Set Solutions to ${policyFile.policy.solutionCount} agents to match the policy.`
    : reviewers.length < policyFile.policy.minimumReviewerCount ? `Keep at least ${policyFile.policy.minimumReviewerCount} reviewer slots for the IDs in the policy.`
    : ''
  const importedPolicyReady = policyFile !== null && !policySetupError
  const [threshold, setThreshold] = useState('50')
  const [leaderId, setLeaderId] = useState('reviewer_1')
  const [reportedProviders, setReportedProviders] = useState<Connection[] | null>(null)
  const [providerCheckFailed, setProviderCheckFailed] = useState(false)
  const providers = reportedProviders ?? (offline ? offlineProviders : providersBeforeHealthCheck)
  const availableProviders = useRef(providers)
  const [credentials, setCredentials] = useState<Partial<Record<Provider, string>>>({})
  const [provider, setProvider] = useState<Provider>('openai')
  const [key, setKey] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [connectionError, setConnectionError] = useState('')
  const [connectionStatus, setConnectionStatus] = useState('')
  const [error, setError] = useState('')
  const [running, setBusy] = useState(false)
  const [pending, setPending] = useState<RunResult | null>(null)
  const decisionSent = useRef(false)
  const reviewRerunSent = useRef(false)
  const [reviewOnlyRunning, setReviewOnlyRunning] = useState(false)
  const busy = running || pending !== null
  const [result, setResult] = useState<RunResult | null>(null)
  const [page, setPage] = useState<'setup' | 'result'>('setup')
  const previousPage = useRef(page)
  const [tab, setTab] = useState<'outcome' | 'answers' | 'reviews'>('outcome')
  const [copied, setCopied] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const keyField = useRef<HTMLInputElement>(null)
  const promptField = useRef<HTMLTextAreaElement>(null)
  const resultHeading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    api.health().then(({ providers }) => {
      availableProviders.current = providers
      setReportedProviders(providers)
    }).catch(failure => {
      if (offline) setError(`Engine demo unavailable: ${failure instanceof Error ? failure.message : 'Start the local Python API.'}`)
      else setProviderCheckFailed(true)
    })
  }, [api, offline])

  useEffect(() => {
    const clearSession = () => {
      setCredentials({}); setKey(''); setPending(null); setResult(null)
      updateModels(offline ? presetModels() : [])
      policySelection.current += 1
      setPolicyFile(null); setPolicyImportError('')
      setStrategy(current => current === 'imported' ? 'plurality' : current)
      setConnectionStatus('Session ended. Keys and results were cleared from this page.')
      setConnectionError(''); setPage('setup')
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    window.addEventListener('governed-session-ended', clearSession)
    return () => window.removeEventListener('governed-session-ended', clearSession)
  }, [offline])

  useEffect(() => {
    const syncPage = () => {
      if (window.location.hash === '#result' && !result?.winner) window.history.replaceState(null, '', window.location.pathname + window.location.search)
      setPage(window.location.hash === '#result' && result?.winner ? 'result' : 'setup')
    }
    syncPage()
    window.addEventListener('hashchange', syncPage)
    return () => window.removeEventListener('hashchange', syncPage)
  }, [result])

  useEffect(() => {
    if (previousPage.current === 'result' && page === 'setup') {
      window.scrollTo(0, 0)
      promptField.current?.focus({ preventScroll: true })
    }
    previousPage.current = page
  }, [page])

  useEffect(() => {
    if (!busy && result && !result.winner && result.status !== 'awaiting_review_confirmation') resultHeading.current?.focus()
  }, [busy, result])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content',
      getComputedStyle(document.documentElement).getPropertyValue('--page').trim())
  }, [theme])

  function toggleTheme() {
    const next = theme === 'light' ? 'dark' : 'light'
    setTheme(next)
    try { localStorage.setItem('governed-answers-theme', next) } catch { /* Theme switching still works when storage is blocked. */ }
  }

  function changed(preserveAnswers = false) {
    if (!preserveAnswers) setResult(null)
    setError('')
    if (window.location.hash === '#result') window.history.replaceState(null, '', window.location.pathname + window.location.search)
    setPage('setup')
  }
  function showResult() {
    if (window.location.hash !== '#result') window.history.pushState(null, '', '#result')
    setPage('result')
  }
  function backToSetup() { window.location.hash = ''; setPage('setup') }
  function updateModels(next: Model[]) {
    connectedModels.current = next
    setModels(next)
  }

  function loadScenario(next: OfflineScenario) {
    scenarioRef.current = next
    setScenario(next)
    setPrompt(next.config.prompt)
    setCriteria(next.config.criteria)
    setSolutions(presetAgents(next.config.solutions))
    setReviewers(presetAgents(next.config.reviewers))
    updateModels(next.connectionError ? [] : presetModels())
    setCredentials({})
    setConnectionError(''); setConnectionStatus(''); setKey(''); setCopied(''); setTab('outcome')
    setStrategy(next.config.strategy)
    setThreshold(String((next.config.ratio ?? 0.5) * 100))
    setLeaderId(next.config.leaderId ?? 'reviewer_1')
    changed()
  }
  function changeModel(kind: 'solution' | 'reviewer', id: string, modelId: string) {
    changed(kind === 'reviewer' && !!result?.reviewRecovery)
    const update = (agents: Agent[]) => agents.map((agent) => agent.id === id ? { ...agent, modelId } : agent)
    if (kind === 'solution') setSolutions(update)
    else setReviewers(update)
  }

  function choosePreset(preset: Strategy) {
    policySelection.current += 1
    setPolicyFile(null); setPolicyImportError('')
    setStrategy(preset)
    changed()
  }

  async function importPolicy(file: File) {
    const selection = ++policySelection.current
    changed()
    setStrategy('imported')
    setPolicyFile(null); setPolicyImportError('')
    if (file.size > maxPolicyBytes) {
      setPolicyImportError('The governance file must be 32 KB or smaller.')
      return
    }
    let source: string
    try {
      source = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    } catch {
      if (selection === policySelection.current) setPolicyImportError('Could not read the file. Save it as UTF-8 and try again.')
      return
    }
    if (selection !== policySelection.current) return
    if (!source.trim()) {
      setPolicyImportError('The governance file is empty.')
      return
    }
    try {
      const policy = await api.validateGovernance(source)
      if (selection !== policySelection.current) return
      const defaultModels = groupModels(connectedModels.current, availableProviders.current)[0]?.models.slice(0, 1) ?? []
      setSolutions(current => resizeAgents(current, policy.solutionCount, 'solution', defaultModels))
      setReviewers(current => current.length >= policy.minimumReviewerCount ? current
        : resizeAgents(current, policy.minimumReviewerCount, 'reviewer', defaultModels))
      setPolicyFile({ name: file.name, source, policy })
    } catch (failure) {
      if (selection !== policySelection.current) return
      const detail = failure instanceof Error ? failure.message : 'The policy could not be validated.'
      setPolicyImportError(`${file.name}: ${detail}`)
    }
  }

  function openConnections() {
    setKey(''); setConnectionError(''); setConnectionStatus('')
    setProvider(providers.find(item => !models.some(model => model.provider === item.id))?.id ?? provider)
    dialog.current?.showModal()
  }

  function finishGuide() {
    markSetupGuideSeen()
    setGuideStep(null)
  }

  function openSetupConnections() {
    if (guideStep === 0) setGuideInConnections(true)
    openConnections()
  }

  async function connect(event: FormEvent) {
    event.preventDefault()
    if (connecting || !connection) return
    setConnectionStatus('')
    if (!offline && connection.keyRequired && !key.trim()) {
      setConnectionError(`Enter an API key for ${connection.name}.`)
      keyField.current?.focus()
      return
    }
    setConnecting(true)
    setConnectionError('')
    try {
      const data = await api.models(provider, key.trim())
      if (!data.models.length) throw new Error('No available text models were found.')
      const nextModels = [...models.filter((model) => model.provider !== provider), ...data.models] as Model[]
      updateModels(nextModels)
      if (!offline) setCredentials((current) => ({ ...current, [provider]: key.trim() }))
      const fill = (agents: Agent[]) => agents.map((agent, index) => ({
        ...agent, modelId: nextModels.some((model) => model.id === agent.modelId)
          ? agent.modelId : nextModels[index % nextModels.length].id,
      }))
      setSolutions(fill)
      setReviewers(fill)
      setKey('')
      setConnectionStatus(catalogConnection
        ? `${connection?.name} connected. API key validated; ${data.models.length} catalog models loaded. Individual model access and credits are checked when you run. Choose Done to assign models or add another provider.`
        : `${connection?.name} connected. ${data.models.length} models available. Add another provider or choose Done to assign models.`)
      setProvider(providers.find(item => !nextModels.some(model => model.provider === item.id))?.id ?? provider)
      changed(!!result?.reviewRecovery)
    } catch (failure) {
      setConnectionError(failure instanceof Error ? failure.message : 'Connection failed.')
    } finally { setConnecting(false) }
  }

  function disconnect(id: Provider) {
    const next = models.filter((model) => model.provider !== id)
    updateModels(next)
    setCredentials((current) => { const updated = { ...current }; delete updated[id]; return updated })
    const clear = (agents: Agent[]) => agents.map((agent) => ({ ...agent,
      modelId: next.some((model) => model.id === agent.modelId) ? agent.modelId : next[0]?.id ?? '' }))
    setSolutions(clear)
    setReviewers(clear)
    setKey(''); setConnectionError('')
    setProvider(id)
    setConnectionStatus(`${providers.find(item => item.id === id)?.name} disconnected. Its key was cleared.${next.length ? ' Affected agents now use an available model.' : ' Connect a provider to assign models again.'}`)
    changed(!!result?.reviewRecovery)
  }

  async function run(event: FormEvent) {
    event.preventDefault()
    if (busy || (strategy === 'imported' && !importedPolicyReady)) return
    if (guideStep !== null) {
      if (!isSetupGuideRunStep(guideStep)) return
      finishGuide()
    }
    setError('')
    if (!prompt.trim()) {
      setError('Enter a prompt.')
      // When Run ends the tour, wait for the prompt to become interactive again.
      if (guideStep !== null) requestAnimationFrame(() => promptField.current?.focus())
      else promptField.current?.focus()
      return
    }
    let config
    try { config = buildConfig(prompt, criteria, solutions, reviewers, models, { strategy,
      ratio: threshold.trim() ? Number(threshold) / 100 : NaN, leaderId, governancePolicy: policyFile?.source }) }
    catch (failure) { setError((failure as Error).message); return }
    setBusy(true)
    setResult(null)
    try {
      const completed = await api.run(config, credentials)
      receiveResult(completed)
    }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'The run failed.') }
    finally { setBusy(false) }
  }

  function receiveResult(completed: RunResult) {
    setResult(completed)
    if (completed.continuation) {
      decisionSent.current = false
      setPending(completed)
    } else if (completed.winner) showResult()
    else setTab('outcome')
  }

  async function decideRetry(retry: boolean, current = pending) {
    if (!current || decisionSent.current) return
    decisionSent.current = true
    setPending(null)
    setBusy(true)
    setError('')
    try { receiveResult(await api.continueRun(current, retry, credentials)) }
    catch (failure) {
      decisionSent.current = false
      setError(failure instanceof Error ? failure.message : 'The reviewer decision could not be completed.')
    }
    finally { setBusy(false) }
  }

  async function rerunReviews(nextReviewers: AgentConfig[]) {
    if (busy || reviewRerunSent.current || !result?.reviewRecovery) return
    reviewRerunSent.current = true
    setBusy(true); setReviewOnlyRunning(true); setError('')
    try {
      const completed = await api.rerunReviews(result, nextReviewers, credentials)
      setReviewers(presetAgents(completed.config.reviewers))
      receiveResult(completed)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Reviews could not be rerun.')
    } finally {
      reviewRerunSent.current = false
      setBusy(false); setReviewOnlyRunning(false)
    }
  }

  function runReviewsFromSetup() {
    if (!result?.reviewRecovery || busy) return
    try { void rerunReviews(buildReviewers(reviewers, models, result.config)) }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'Check the reviewer configuration.') }
  }

  async function copy(output: Output) {
    try { await navigator.clipboard.writeText(output.text ?? ''); setCopied(output.id); setTimeout(() => setCopied(''), 1800) }
    catch { setError('Could not copy the answer.') }
  }

  const connection = providers.find((item) => item.id === provider)
  const localSetupOptions = offline
    ? []
    : localProviderSetup.filter(local => !providers.some(item => item.id === local.id))
  const setupNote = localSetupOptions.find(item => item.id === provider)
  const catalogConnection = !offline && hasModelCatalog(provider)
  const connectedProviders = providers.filter(item => models.some(model => model.provider === item.id))
  const names = outputName
  const outcome = result ? describeOutcome(result) : null

  const answer = (output: Output) => <article className="answer-item" key={output.id}>
    <div className="item-heading"><div><strong>{names(output.id)}</strong><span>{providers.find((provider) => provider.id === output.provider)?.name}: {output.model}</span></div>
      {output.text && <button className="icon-button" type="button" title="Copy answer" aria-label={`Copy ${names(output.id)}`} onClick={() => copy(output)}>
        {copied === output.id ? <Check size={17} /> : <Clipboard size={17} />}
      </button>}
    </div>
    <p className={output.text ? 'answer-text' : 'error-text'}>{output.text ?? output.error}</p>
  </article>

  return <div className="app" onKeyDown={event => {
    if (event.key === 'Escape' && guideStep !== null && !guideInConnections) {
      event.preventDefault()
      finishGuide()
    }
  }}>
    <header className="app-header"><div className="brand"><a className="brand-link" href="https://besser-pearl.org/" aria-label="BESSER website"><img className="brand-logo" src="/besser-logo.png" alt="BESSER" width="128" height="34" /></a><h1>LLM Agora</h1></div>
      <div className="header-actions">{page === 'setup' && !offline && <button className="plain-button" type="button" disabled={busy}
        onClick={() => setGuideStep(0)}>How to use</button>}{page === 'setup' && <button className="plain-button" type="button" disabled={busy} onClick={openConnections}>
        <KeyRound size={17} /> Connections <span className="connection-count">{new Set(models.map((model) => model.provider)).size}</span>
      </button>}<button className="icon-button theme-toggle" type="button" aria-label="Dark mode" aria-pressed={theme === 'dark'}
        title={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`} onClick={toggleTheme}>
        {theme === 'light' ? <Moon size={18} /> : <Sun size={18} />}
      </button><a className="icon-button" href="https://github.com/BESSER-PEARL/llm-agora" target="_blank" rel="noopener noreferrer"
        aria-label="View project on GitHub (opens in a new tab or window)" title="View project on GitHub">
        <svg width="18" height="18" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" focusable="false">
          <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.65 7.65 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
        </svg>
      </a></div>
    </header>
    {offline && <section className="offline-banner" aria-label="Offline demo mode">
      <div className="offline-heading"><strong>Offline demo · Real governance engine</strong><a href={window.location.pathname}>Exit demo</a></div>
      <p>Artificial answers and reviewer choices; the local engine calculates the outcome. Requires the Python API. No LLM calls or API keys.</p>
      {result?.execution && <p>Engine {result.execution.engineVersion ?? 'version unavailable'} · Scenario: {scenario.label}</p>}
      <div className="offline-controls"><label htmlFor="offline-scenario">Scenario</label>
        <select id="offline-scenario" value={scenario.id} disabled={busy || connecting} aria-describedby="offline-description"
          onChange={event => loadScenario(offlineScenarios.find(item => item.id === event.target.value)!)}>
          {offlineScenarios.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
        <button type="button" className="plain-button" disabled={busy || connecting} onClick={() => loadScenario(scenario)}>Reload preset</button>
      </div>
      <p id="offline-description">{scenario.description} Edited setups must match the preset.</p>
    </section>}
    <p className="sr-only" role="status" aria-atomic="true">{!running ? outcome?.announcement : ''}</p>
    <main>
      {page === 'result' && result?.winner ? <WinnerPage result={result} providers={providers} onBack={backToSetup} /> : <>
      {!offline && <section className="connection-setup" aria-label="Provider connections">
        <div><h2>{connectedProviders.length ? 'Provider connections' : 'Connect your models'}</h2>
          <p>{connectedProviders.length ? connectedProviders.map(item => item.name).join(' · ') : 'Enter your API keys to configure solution and reviewer models.'}</p>
          <p>Keys stay in memory for this page and are cleared on refresh. You can connect several providers.</p></div>
        <button data-guide="provider" className={connectedProviders.length ? 'plain-button' : 'primary-button'} type="button" disabled={busy} onClick={openSetupConnections}>
          <KeyRound size={17} /> {connectedProviders.length === providers.length ? 'Manage connections' : connectedProviders.length ? 'Add another provider' : 'Connect a provider'}
        </button>
      </section>}
      <form onSubmit={run} noValidate>
        <div data-guide="prompt">
          <label className="prompt-label" htmlFor="prompt">Your prompt</label>
          <textarea ref={promptField} id="prompt" className="prompt-input" rows={4} maxLength={20000} value={prompt}
            disabled={busy} onChange={(event) => { setPrompt(event.target.value); changed() }} placeholder="What would you like to ask?" />
        </div>
        <details data-guide="criteria" className="criteria"><summary>Review criteria <span>Optional</span></summary>
          <label className="sr-only" htmlFor="criteria">Review criteria</label>
          <textarea id="criteria" rows={3} maxLength={4000} disabled={busy} value={criteria}
            onChange={(event) => { setCriteria(event.target.value); changed() }} placeholder={defaultCriteria} />
        </details>
        <fieldset data-guide="models" disabled={busy} className="agent-groups">
          <AgentGroup kind="solution" title="Solutions" agents={solutions} models={models} providers={providers}
            onCount={(count) => { changed(); setSolutions((current) => resizeAgents(current, count, 'solution', models)) }} onModel={changeModel} />
          <AgentGroup kind="reviewer" title="Reviewers" agents={reviewers} models={models} providers={providers}
            onCount={(count) => { changed(!!result?.reviewRecovery); setReviewers((current) => resizeAgents(current, count, 'reviewer', models)); if (Number(leaderId.split('_')[1]) > count && !result?.reviewRecovery) setLeaderId('reviewer_1') }} onModel={changeModel} />
        </fieldset>
        <div className="run-bar"><div data-guide="governance" className="governance-fields">
          <div className="rule-field"><label htmlFor="governance">Governance</label>
            <div className="governance-choices">
              <select id="governance" disabled={busy} value={strategy === 'imported' ? '' : strategy}
                onChange={event => choosePreset(event.currentTarget.value as Strategy)} aria-describedby="policy-help">
                {strategy === 'imported' && <option value="" disabled>Choose a preset</option>}
                <option value="plurality">Most votes (plurality)</option>
                <option value="majority">Majority</option>
                <option value="absolute_majority">Absolute majority</option>
                <option value="leader_driven">Leader-driven</option>
              </select>
              {!offline && <div className="governance-upload">
                <span>or</span>
                <button className="plain-button" type="button" disabled={busy} onClick={() => policyFileInput.current?.click()}>
                  Upload governance file
                </button>
                <input ref={policyFileInput} type="file" disabled={busy} hidden
                  onChange={event => {
                    const file = event.currentTarget.files?.[0]
                    event.currentTarget.value = ''
                    if (file) void importPolicy(file)
                  }} />
              </div>}
            </div>
          </div>
          {(strategy === 'majority' || strategy === 'absolute_majority') && <div className="rule-field">
            <label htmlFor="threshold">Threshold (%)</label><input id="threshold" type="number" min="0" max="100" step="any" disabled={busy} value={threshold}
              onChange={event => { setThreshold(event.target.value); changed() }} />
          </div>}
          {strategy === 'leader_driven' && <div className="rule-field"><label htmlFor="leader">Leader</label>
            <select id="leader" value={leaderId} disabled={busy} onChange={event => { setLeaderId(event.target.value); changed() }}>
              {reviewers.map((agent, index) => <option key={agent.id} value={agent.id}>Reviewer {index + 1}</option>)}
            </select>
          </div>}
          {strategy === 'imported' && <div className="policy-import">
            {policyImportError ? <p className="error-text" role="alert">{policyImportError}</p>
              : !policyFile ? <p className="policy-help" role="status">Validating governance file…</p>
              : policySetupError ? <p className="error-text" role="alert">{policySetupError}</p>
              : <p className="policy-help" role="status">Using {policyFile.name}. Policy {policyFile.policy.policyId} has {policyFile.policy.reviewerIds.length} eligible reviewers and requires at least {policyFile.policy.minimumParticipants} valid choices.</p>}
          </div>}
        </div><RunActions busy={busy} running={running} pending={!!pending} reviewOnlyRunning={reviewOnlyRunning}
          runDisabled={strategy === 'imported' && !importedPolicyReady}
          canReviewOnly={!offline && !!result?.reviewRecovery && (strategy !== 'imported' || importedPolicyReady)}
          onReviewOnly={runReviewsFromSetup} /></div>
        {!offline && result?.reviewRecovery && <p className="policy-help">Run starts new answers and reviews. Run reviews only uses the saved answers and the reviewer selections above. You can change reviewers or connections without losing the saved answers; the original prompt, criteria, and governance rule stay fixed.</p>}
        {!offline && result?.status === 'incomplete' && !result.reviewRecovery && <p className="policy-help">This result has no saved-answer recovery token. Restart the backend and start a new run to enable partial decisions and review-only reruns.</p>}
        <p id="policy-help" className="policy-help">{strategy === 'plurality'
          ? 'The answer with the most votes wins, even with less than half of the votes. Every reviewer must choose an answer. A tie means no winner.'
          : strategy === 'majority'
          ? 'The answer with the most votes must exceed the threshold among reviewers who choose an answer. Abstentions are excluded. Ties have no winner.'
          : strategy === 'absolute_majority'
          ? 'The answer with the most votes must exceed the threshold among all reviewers, including those who abstain. Ties have no winner.'
          : strategy === 'imported'
          ? 'Choose a text file containing only the Governance DSL code for one policy. List consecutive solution IDs starting at solution_1 and refer to reviewers by ID. The file sets the solution count and adds any reviewer slots it needs.'
          : 'The selected leader chooses the winning answer. Other reviews are advisory. Without a valid choice from the leader, no winner is selected.'}</p>
        {busy && <p className="run-status" role="status">{pending ? 'Waiting for your reviewer retry decision.' : reviewOnlyRunning ? 'Reviewing saved answers; solution agents are not running…' : result?.continuation ? 'Finalizing reviewer results...' : offline ? 'Evaluating artificial responses with the governance engine...' : 'Generating answers and reviewer choices...'}</p>}
        {error && <p className="error-text" role="alert">{error}</p>}
        {error && result?.continuation && !busy && <button type="button" className="plain-button"
          onClick={() => decideRetry(false, result)}>Continue without retry</button>}
      </form>
      {result?.winner && <div className="previous-result"><span>An answer was selected for this setup.</span>
        <button className="plain-button" type="button" onClick={showResult}>View selected answer</button></div>}
      {result && !result.winner && outcome && <section className="results" aria-label="Run result" aria-describedby="outcome-description">
        <div className="results-heading"><h2 ref={resultHeading} tabIndex={-1}>{outcome.title}</h2>
          <span className={`status ${result.status === 'failed' ? 'status-failed' : result.status === 'no_decision' ? 'status-neutral' : 'unresolved'}`}>{outcome.label}</span></div>
        <p id="outcome-description" className="outcome-reason">{outcome.explanation}</p>
        <PartialDecision result={result} />
        <div className="tabs" role="tablist" aria-label="Result views">
          {([['outcome', 'Outcome'], ['answers', `Answers (${result.solutions.length})`], ['reviews', `Reviews (${result.reviews.length})`]] as const).map(([id, label]) =>
            <button type="button" key={id} role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls={`panel-${id}`}
              tabIndex={tab === id ? 0 : -1} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}
              onKeyDown={(event) => {
                const ids = ['outcome', 'answers', 'reviews'] as const
                let index = ids.indexOf(id)
                if (event.key === 'ArrowRight') index = (index + 1) % ids.length
                else if (event.key === 'ArrowLeft') index = (index + ids.length - 1) % ids.length
                else if (event.key === 'Home') index = 0
                else if (event.key === 'End') index = ids.length - 1
                else return
                event.preventDefault(); setTab(ids[index]); document.getElementById(`tab-${ids[index]}`)?.focus()
              }}>{label}</button>)}
        </div>
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === 'outcome' && (result.decision ? <DecisionDetails result={result} /> : <p className="empty-result">
            {result.status === 'failed' ? 'Open Answers to inspect the solution responses.' : 'Answers and reviewer responses are preserved.'}
          </p>)}
          {tab === 'answers' && <div className="output-list">{result.solutions.map(answer)}</div>}
          {tab === 'reviews' && <ReviewerList result={result} providers={providers} />}
        </div>
      </section>}
      </>}
    </main>
    <dialog ref={dialog} className="connection-dialog" aria-labelledby="connections-title" aria-describedby="connections-help"
      onClose={() => {
        if (guideInConnections) {
          setGuideInConnections(false)
          setGuideStep(1)
        }
      }}
      onCancel={(event) => { if (connecting) event.preventDefault(); else setKey('') }}>
      <div className="dialog-header"><h2 id="connections-title">Connections</h2><button type="button" className="icon-button" title="Close connections" aria-label="Close connections" disabled={connecting} onClick={() => { setKey(''); dialog.current?.close() }}><X size={19} /></button></div>
      <p id="connections-help" className="connection-help">{offline
        ? <>API-key entry is hidden in offline demo mode. <a href={window.location.pathname}>Exit demo to connect providers</a>.</>
        : 'Configure providers one at a time, then assign their models to any solution or reviewer agent. Keys stay in memory for this page and are cleared on refresh.'}</p>
      {guideInConnections && <p className="connection-guide">Choose your provider, enter its API key if required, and click Connect provider. Choose Done to continue the tour.</p>}
      {!offline && <p className="policy-help" id="key-privacy">During connection setup and runs, this website sends the required keys to its server, then to the matching providers. Only enter keys if you trust the site operator. Disconnect or refresh to clear them from this page.</p>}
      {connectedProviders.map((item) =>
        <div className="connected-row" key={item.id}><span><Check size={15} /> {item.name} · {models.filter(model => model.provider === item.id).length} {!offline && hasModelCatalog(item.id) ? 'catalog models' : 'models'}</span>
          <button type="button" className="icon-button" title={`Disconnect ${item.name}`} aria-label={`Disconnect ${item.name}`} disabled={connecting} onClick={() => disconnect(item.id)}><X size={16} /></button></div>)}
      <p className="connection-status" role="status" aria-atomic="true">{connectionStatus}</p>
      <form onSubmit={connect}><label htmlFor="provider">Provider</label><select id="provider" disabled={connecting} value={provider}
        aria-describedby={setupNote ? 'local-provider-setup' : undefined}
        onChange={(event) => { setProvider(event.target.value as Provider); setKey(''); setConnectionError('') }}>
        {providers.map((item) => <option key={item.id} value={item.id}>{item.name}{connectedProviders.some(connected => connected.id === item.id) ? ' · Connected' : ''}</option>)}
        {localSetupOptions.map(item => <option key={item.id} value={item.id}>{item.name}{reportedProviders !== null ? ' · Local setup' : ''}</option>)}
      </select>
        {setupNote ? <p id="local-provider-setup" className="connection-help">
          {reportedProviders !== null ? <>
            {setupNote.name} is unavailable on this hosted instance. {setupNote.instructions}{' '}
            <a href={localProviderSetupUrl} target="_blank" rel="noopener noreferrer">View setup instructions</a>
          </> : providerCheckFailed
            ? `Could not check whether ${setupNote.name} is available. Refresh the page to try again.`
            : `Checking whether ${setupNote.name} is available…`}
        </p> : offline ? <p className="policy-help">Demo connection: loads local model fixtures. No API key required.</p> : <>
          <label htmlFor="provider-key">API key {connection?.keyRequired ? '' : '(optional)'}</label>
          {connection?.keyRequired && <p className="policy-help">Your API key is validated before this connection is added. This check does not generate a response. Individual model access and credits are checked when you run.</p>}
          <input ref={keyField} id="provider-key" type="password" autoComplete="off" spellCheck={false} aria-invalid={!!connectionError} aria-describedby={['key-privacy', connectionError ? 'connection-error' : ''].filter(Boolean).join(' ')} disabled={connecting} value={key} onChange={(event) => setKey(event.target.value)} />
          {connectedProviders.some(item => item.id === provider) && <p className="policy-help">Enter a key to update this connection. The current connection stays active if the update fails.</p>}
        </>}
        {connectionError && <p id="connection-error" className="error-text" role="alert">{connectionError}</p>}
        {!setupNote && <button type="submit" className="primary-button" disabled={connecting}>{connecting && <LoaderCircle className="spin" size={16} />}{connecting ? 'Connecting' : offline ? 'Load models' : connectedProviders.some(item => item.id === provider) ? 'Update connection' : 'Connect provider'}</button>}
      </form>
      <div className="connection-actions">
        <button type="button" className="plain-button" disabled={connecting || busy} onClick={async () => {
          try { await api.endSession() } catch (failure) { setConnectionError(failure instanceof Error ? failure.message : 'Could not end session.') }
        }}>End session</button>
        <button type="button" className="plain-button" disabled={connecting} onClick={() => { setKey(''); dialog.current?.close() }}>Done</button></div>
    </dialog>
    {guideStep !== null && !guideInConnections && page === 'setup' && <SetupGuide index={guideStep}
      onChange={setGuideStep} onFinish={finishGuide} onConnections={openSetupConnections} />}
    {pending?.continuation && <ReviewerRetryDialog count={pending.continuation.reviewerIds.length} onDecision={decideRetry} />}
  </div>
}

function AgentGroup({ kind, title, agents, models, providers, onCount, onModel }: {
  kind: 'solution' | 'reviewer'; title: string; agents: Agent[]; models: Model[]; providers: Connection[];
  onCount: (count: number) => void; onModel: (kind: 'solution' | 'reviewer', id: string, modelId: string) => void;
}) {
  const groups = groupModels(models, providers)
  return <section className="agent-group" aria-label={title}><div className="group-heading"><h2>{kind === 'solution' ? <MessagesSquare size={16} /> : <ShieldCheck size={16} />}{title}</h2><div className="count-field">
    <label htmlFor={`${kind}-count`}>Agents</label><select id={`${kind}-count`} value={agents.length} onChange={(event) => onCount(Number(event.target.value))}>
      {(kind === 'solution' ? [2, 3, 4, 5, 6, 7, 8, 9] : [1, 2, 3, 4, 5, 6, 7, 8, 9]).map((count) => <option key={count}>{count}</option>)}</select></div></div>
    <div className="agent-list">{agents.map((agent, index) => <div className="agent-row" key={agent.id}>
      <label htmlFor={`${agent.id}-model`}>{kind === 'solution' ? 'Solution' : 'Reviewer'} {index + 1}</label>
      <select id={`${agent.id}-model`} value={agent.modelId} title={models.find((model) => model.id === agent.modelId)?.name}
        disabled={!models.length} onChange={(event) => onModel(kind, agent.id, event.target.value)}>
        {!models.length && <option value="">No connected models</option>}
        {groups.map(({ provider, models }) =>
          <optgroup key={provider.id} label={provider.name}>{models.map((model) =>
            <option key={model.id} value={model.id}>{model.name}</option>)}</optgroup>)}
      </select></div>)}</div></section>
}
export default App
