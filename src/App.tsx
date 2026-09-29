import { useEffect, useMemo, useRef, useState } from 'react'
import { compileConfig, fingerprint } from './domain/compiler'
import { simulate, scenarios, syntheticSources } from './domain/simulator'
import {
  createConfig,
  getTemplate,
  layerRole,
  procedureLabel,
  procedures,
  resizeLayers,
  templates,
} from './domain/templates'
import type {
  EngineDecision,
  EngineSimulationResponse,
  LayerConfig,
  Procedure,
  RunConfig,
  RunStatus,
  ScenarioId,
  Simulation,
  TemplateId,
  TraceEvent,
} from './domain/types'

type Screen = 'configure' | 'simulate' | 'audit'

function download(name: string, contents: string, type: string) {
  const blob = new Blob([contents], { type })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

function statusLabel(status: RunStatus | EngineDecision): string {
  return status === 'human_review' ? 'Human review' : status.charAt(0).toUpperCase() + status.slice(1)
}

function App() {
  const [config, setConfig] = useState<RunConfig>(() => createConfig('panel'))
  const [scenarioId, setScenarioId] = useState<ScenarioId>('support')
  const [screen, setScreen] = useState<Screen>('configure')
  const [run, setRun] = useState<Simulation | null>(null)
  const [engineResponse, setEngineResponse] = useState<EngineSimulationResponse | null>(null)
  const [runError, setRunError] = useState('')
  const [running, setRunning] = useState(false)
  const requestId = useRef(0)
  const [visibleEvents, setVisibleEvents] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [hash, setHash] = useState('')
  const [copyState, setCopyState] = useState('Copy DSL')
  const compiled = useMemo(() => compileConfig(config), [config])
  const totalAgents = config.layers.reduce((sum, layer) => sum + layer.agentCount, 0)
  const template = getTemplate(config.templateId)

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [screen])

  useEffect(() => {
    let active = true
    if (compiled.errors.length > 0) {
      setHash('')
      return
    }
    fingerprint(config, compiled.dsl).then((value) => {
      if (active) setHash(value)
    }).catch(() => {
      if (active) setHash('')
    })
    return () => { active = false }
  }, [compiled.dsl, compiled.errors.length, config])

  useEffect(() => {
    if (!playing || !run) return
    if (visibleEvents >= run.events.length) {
      setPlaying(false)
      return
    }
    const timer = window.setTimeout(() => setVisibleEvents((count) => count + 1), 650)
    return () => window.clearTimeout(timer)
  }, [playing, run, visibleEvents])

  function changeConfig(next: RunConfig) {
    requestId.current += 1
    setConfig(next)
    setRun(null)
    setEngineResponse(null)
    setRunError('')
    setRunning(false)
    setVisibleEvents(0)
    setPlaying(false)
  }

  function selectTemplate(id: TemplateId) {
    changeConfig(createConfig(id))
  }

  function changeLayer(index: number, patch: Partial<LayerConfig>) {
    changeConfig({
      ...config,
      layers: config.layers.map((layer, layerIndex) => layerIndex === index ? { ...layer, ...patch } : layer),
    })
  }

  async function startRun() {
    if (compiled.errors.length) return
    const thisRequest = ++requestId.current
    setRunning(true)
    setRunError('')
    setRun(null)
    setEngineResponse(null)
    setVisibleEvents(0)
    setPlaying(false)
    try {
      const response = await fetch('/api/simulations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ schemaVersion: '0.1.0', config, scenarioId }),
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({})) as { detail?: string }
        throw new Error(payload.detail || (response.status >= 500
          ? 'The local Python API is unavailable. Start the orchestrator, then try again.'
          : `The local API returned HTTP ${response.status}.`))
      }
      const result = await response.json() as EngineSimulationResponse
      if (result.mode !== 'synthetic-engine-demo' || result.dsl !== compiled.dsl
        || JSON.stringify(result.workflow) !== JSON.stringify(compiled.workflow)) {
        throw new Error('The server policy differs from the form preview. The run was stopped.')
      }
      const next = simulate(config, scenarioId, result.engineAudit)
      const traceOutputs = next.events.filter((event) => event.type === 'agent_output'
        || event.type === 'invalid_output' || event.type === 'abstention')
      if (result.outputs.length !== traceOutputs.length || result.outputs.some((output, index) => {
        const event = traceOutputs[index]
        const kind = event.type === 'agent_output' ? 'vote'
          : event.type === 'invalid_output' ? 'invalid' : 'abstain'
        return output.policyId !== event.policyId || output.participantId !== event.participantId
          || output.kind !== kind || output.vote !== (kind === 'vote' ? event.vote : undefined)
          || output.rationale !== event.detail
          || JSON.stringify(output.sourceIds) !== JSON.stringify(event.sourceIds ?? [])
      })) {
        throw new Error('The scripted trace differs from the ballots submitted to the Decision Engine.')
      }
      if (thisRequest !== requestId.current) return
      setEngineResponse(result)
      setRun(next)
      setPlaying(true)
    } catch (error) {
      if (thisRequest !== requestId.current) return
      setRunError(error instanceof TypeError
        ? 'Cannot reach the local Python API. Start the orchestrator, then try again.'
        : error instanceof Error ? error.message : 'The governed run failed.')
    } finally {
      if (thisRequest === requestId.current) setRunning(false)
    }
  }

  async function copyDsl() {
    try {
      await navigator.clipboard.writeText(compiled.dsl)
      setCopyState('Copied')
      window.setTimeout(() => setCopyState('Copy DSL'), 1500)
    } catch {
      setCopyState('Copy unavailable')
    }
  }

  function exportAudit() {
    if (!run) return
    const payload = {
      schemaVersion: '0.1.0',
      configurationFingerprint: hash,
      config,
      workflowSpec: engineResponse?.workflow,
      governanceDsl: engineResponse?.dsl,
      simulation: run,
      engineInputs: engineResponse?.outputs,
      engineAudit: engineResponse?.engineAudit,
      notice: 'Synthetic agent outputs; policy decisions evaluated by the existing Python Governance Decision Engine. No provider calls occurred.',
    }
    download('governance-llm-web-audit.json', JSON.stringify(payload, null, 2), 'application/json')
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true"><span>✳</span></div>
          <div><strong>governance-llm-web</strong><span>LOCAL DEMO / 0.1</span></div>
        </div>
        <div className="sidebar-section-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          <button className={screen === 'configure' ? 'active' : ''} onClick={() => setScreen('configure')}>
            <span className="nav-icon">▦</span><span>Configure</span><span className="nav-index">01</span>
          </button>
          <button className={screen === 'simulate' ? 'active' : ''} onClick={() => setScreen('simulate')}>
            <span className="nav-icon">▷</span><span>Simulate</span><span className="nav-index">02</span>
          </button>
          <button className={screen === 'audit' ? 'active' : ''} onClick={() => setScreen('audit')}>
            <span className="nav-icon">≡</span><span>Audit trail</span><span className="nav-index">03</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note"><span className="live-dot" /> LOCAL ENGINE DEMO</div>
          <p>Explore governance rules with synthetic data. No providers or credentials are connected.</p>
          <div className="sidebar-rule" />
          <div className="sidebar-meta"><span>POLICY FORMAT</span><strong>Governance DSL</strong></div>
          <div className="sidebar-meta"><span>EXECUTION</span><strong>Scripted + governed</strong></div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">PROJECTS <span>/</span> GOVERNANCE-LLM-WEB <span>/</span> <strong>{screen.toUpperCase()}</strong></div>
          <div className="topbar-right"><span className="topbar-pill"><span className="live-dot" /> LOCAL DEMO</span><span className="avatar">GW</span></div>
        </header>

        {screen === 'configure' && (
          <div className="page-content">
            <div className="page-heading configure-heading">
              <div>
                <div className="eyebrow">DESIGN A DELIBERATION <span> / 01</span></div>
                <h1>Governance, made <em>visible.</em></h1>
                <p>Shape a multi-agent deliberation. Every selection becomes inspectable policy text, with no policy written by an LLM.</p>
              </div>
              <div className="heading-decoration" aria-hidden="true"><span>01</span><i /><i /><i /></div>
            </div>

            <div className="stats-row">
              <div className="stat-card"><span>ACTIVE TEMPLATE</span><strong>{template.shortName}</strong><small>Curated workflow</small></div>
              <div className="stat-card"><span>LAYERS</span><strong>{String(config.layers.length).padStart(2, '0')}</strong><small>Governed phases</small></div>
              <div className="stat-card"><span>AGENTS</span><strong>{String(totalAgents).padStart(2, '0')}</strong><small>Named participants</small></div>
              <div className="stat-card stat-accent"><span>POLICY SOURCE</span><strong>Form → DSL</strong><small>Deterministic compilation</small></div>
            </div>

            <div className="configure-grid">
              <div className="left-stack">
                <section className="panel template-panel">
                  <div className="section-topline"><div><span className="step-number">01</span><h2>Choose a starting structure</h2></div><span className="subtle-label">3 CURATED TEMPLATES</span></div>
                  <div className="template-grid">
                    {templates.map((item) => (
                      <button key={item.id} type="button" className={`template-card ${config.templateId === item.id ? 'selected' : ''} accent-${item.accent}`} onClick={() => selectTemplate(item.id)} aria-pressed={config.templateId === item.id}>
                        <div className="template-top"><span className="template-icon">{item.icon}</span><span className="template-number">{item.number}</span></div>
                        <strong>{item.name}</strong><p>{item.description}</p>
                        <span className="template-select">{config.templateId === item.id ? '● Selected' : '○ Select template'}</span>
                      </button>
                    ))}
                  </div>
                </section>

                <section className="panel layers-panel">
                  <div className="section-topline"><div><span className="step-number">02</span><h2>Configure the layers</h2></div><span className="subtle-label">{config.layers.length} / {template.maxLayers} LAYERS</span></div>
                  <div className="layer-count-row"><div><strong>Number of layers</strong><p>Each layer gets its own participants and decision procedure.</p></div><div className="stepper"><button aria-label="Remove layer" disabled={config.layers.length <= template.minLayers} onClick={() => changeConfig(resizeLayers(config, config.layers.length - 1))}>−</button><span>{config.layers.length}</span><button aria-label="Add layer" disabled={config.layers.length >= template.maxLayers} onClick={() => changeConfig(resizeLayers(config, config.layers.length + 1))}>+</button></div></div>
                  <div className="layer-list">
                    {config.layers.map((layer, index) => (
                      <div className="layer-row" key={layer.id}>
                        <div className="layer-rail"><span>{String(index + 1).padStart(2, '0')}</span><i /></div>
                        <div className="layer-main"><div className="layer-title"><strong>{layerRole(config.templateId, index, config.layers.length)}</strong><span>{layer.id}</span></div><p>{compiled.workflow.layers[index].visibility}</p>
                          <div className="field-grid"><label><span>AGENTS IN THIS LAYER</span><div className="mini-stepper"><button aria-label={`Remove agent from layer ${index + 1}`} disabled={layer.agentCount <= 1} onClick={() => changeLayer(index, { agentCount: layer.agentCount - 1 })}>−</button><strong>{layer.agentCount}</strong><button aria-label={`Add agent to layer ${index + 1}`} disabled={layer.agentCount >= 8} onClick={() => changeLayer(index, { agentCount: layer.agentCount + 1 })}>+</button></div></label><label><span>GOVERNANCE PROCEDURE</span><select value={layer.procedure} onChange={(event) => changeLayer(index, { procedure: event.target.value as Procedure })}>{procedures.filter((procedure) => config.templateId !== 'consensus' || index !== 0 || procedure.id === 'ConsensusPolicy').map((procedure) => <option key={procedure.id} value={procedure.id}>{procedure.label}</option>)}</select><small className="procedure-help">{procedures.find((procedure) => procedure.id === layer.procedure)?.description}</small></label><label><span>DEADLINE (DAYS)</span><input type="number" min="1" max="365" step="1" value={layer.deadlineDays ?? 1} onChange={(event) => changeLayer(index, { deadlineDays: Number(event.target.value) })} /><small className="procedure-help">Starts when this layer opens.</small></label></div>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              </div>

              <div className="right-stack">
                <section className="panel workflow-panel">
                  <div className="panel-heading"><div><span className="section-kicker">LIVE STRUCTURE</span><h2>Workflow map</h2></div><span className="small-badge">{config.templateId === 'panel' ? 'PARALLEL' : 'SEQUENTIAL'}</span></div>
                  <div className="workflow-map">
                    <div className="workflow-node origin-node"><span className="node-icon">◇</span><div><strong>Named candidate</strong><small>One proposition to assess</small></div></div>
                    {config.layers.map((layer, index) => <div className="workflow-segment" key={layer.id}><div className="connector"><i /></div><div className="workflow-node phase-node"><span className="node-index">{String(index + 1).padStart(2, '0')}</span><div><strong>{layerRole(config.templateId, index, config.layers.length)}</strong><small>{layer.agentCount} agents · {procedureLabel(layer.procedure)} · {layer.deadlineDays ?? 1} day deadline</small></div><span className="node-agents">{Array.from({ length: Math.min(layer.agentCount, 4) }, (_, n) => <i key={n} />)}{layer.agentCount > 4 && <b>+{layer.agentCount - 4}</b>}</span></div></div>)}
                    <div className="workflow-segment"><div className="connector"><i /></div><div className="workflow-node outcome-node"><span className="node-icon">✓</span><div><strong>Governed decision</strong><small>Then run disposition</small></div></div></div>
                  </div>
                  <div className="map-caption"><span className="legend-dot" /> Agent calls and visibility belong to WorkflowSpec. Voting rules belong to DSL.</div>
                </section>

                <section className="panel dsl-panel">
                  <div className="panel-heading"><div><span className="section-kicker">COMPILED FROM YOUR FORM</span><h2>Governance DSL</h2></div><span className="small-badge code-badge">.gov</span></div>
                  <div className="code-toolbar"><span><i /> governance-policy.gov</span><div><button onClick={copyDsl}>{copyState}</button><button onClick={() => download('governance-policy.gov', compiled.dsl, 'text/plain')}>Download</button></div></div>
                  <pre className="code-preview"><code>{compiled.dsl.split('\n').map((line, index) => <span className={`code-line ${/^\s*(Scopes|Participants|ComposedPolicy|MajorityPolicy|AbsoluteMajorityPolicy|ConsensusPolicy)/.test(line) ? 'code-key' : ''}`} key={index}><span className="line-number">{String(index + 1).padStart(2, '0')}</span><span>{line || ' '}</span></span>)}</code></pre>
                  <div className="fingerprint">SHA-256 <strong title={hash}>{hash ? `${hash.slice(0, 12)}…` : 'calculating…'}</strong><span> · schema v{config.schemaVersion}</span></div>
                </section>
              </div>
            </div>

            <section className="validation-panel"><div className="validation-title"><span>!</span><strong>Integration boundary</strong><small>{compiled.errors.length === 0 ? 'READY FOR SIMULATION' : 'ACTION REQUIRED'}</small></div><div className="validation-items">{compiled.errors.map((error) => <p className="error" key={error}>{error}</p>)}{compiled.warnings.map((warning) => <p key={warning}>{warning}</p>)}</div></section>
            <div className="page-actions"><span>Next: select a synthetic scenario and inspect its event trace.</span><button className="primary-button" disabled={compiled.errors.length > 0} onClick={() => setScreen('simulate')}>Continue to simulation <span>→</span></button></div>
          </div>
        )}

        {screen === 'simulate' && (
          <div className="page-content">
            <div className="page-heading"><div><div className="eyebrow">REPLAY A SYNTHETIC RUN <span> / 02</span></div><h1>Watch the decision <em>form.</em></h1><p>Choose a scripted evidence pattern. The local Python API evaluates its votes with the Governance Decision Engine; no provider is called.</p></div></div>
            <div className="simulate-grid">
              <div className="left-stack">
                <section className="panel scenario-panel"><div className="section-topline"><div><span className="step-number">01</span><h2>Select a scenario</h2></div><span className="subtle-label">SYNTHETIC FIXTURES</span></div><div className="scenario-list">{scenarios.map((scenario) => <button key={scenario.id} className={`scenario-card ${scenarioId === scenario.id ? 'selected' : ''}`} onClick={() => { requestId.current += 1; setScenarioId(scenario.id); setRun(null); setEngineResponse(null); setRunError(''); setRunning(false); setPlaying(false); setVisibleEvents(0) }} aria-pressed={scenarioId === scenario.id}><span className="radio-ring" /><span><strong>{scenario.label}</strong><small>{scenario.subtitle}</small></span><span className="scenario-chevron">↗</span></button>)}</div><div className="scenario-actions"><button className="primary-button" disabled={running} onClick={startRun}>{running ? 'Evaluating…' : run ? 'Replay with engine' : 'Run with engine'} <span>▷</span></button><span>Local Python API · no provider calls</span></div>{runError && <p className="run-error" role="alert">{runError}</p>}</section>
                <section className="panel candidate-panel"><span className="section-kicker">PROPOSAL UNDER REVIEW</span><blockquote>{scenarios.find((scenario) => scenario.id === scenarioId)?.candidate}</blockquote><p>All votes refer to this single named candidate. Other ideas and objections remain in the audit record.</p></section>
              </div>
              <div className="right-stack">
                <section className="panel trace-panel"><div className="panel-heading"><div><span className="section-kicker">SCRIPTED EVENTS · ENGINE DECISIONS</span><h2>Deliberation trace</h2></div><span className="small-badge">{run ? `${visibleEvents} / ${run.events.length}` : 'NOT STARTED'}</span></div>
                  {run ? <><div className="trace-controls"><button onClick={() => { setVisibleEvents(0); setPlaying(false) }}>↺ Reset</button><button onClick={() => { setVisibleEvents((count) => Math.min(run.events.length, count + 1)); setPlaying(false) }}>Step →</button><button onClick={() => { setPlaying((value) => !value) }}>{playing ? 'Ⅱ Pause' : '▷ Play'}</button><button onClick={() => { setVisibleEvents(run.events.length); setPlaying(false) }}>Show all</button></div><div className="trace-progress"><i style={{ width: `${(visibleEvents / run.events.length) * 100}%` }} /></div><div className="event-list">{run.events.slice(0, visibleEvents).map((event) => <TraceItem key={event.sequence} event={event} />)}</div>{visibleEvents === 0 && <div className="trace-empty">The trace is ready. Press Play or Step to inspect each event.</div>}</> : <div className="trace-empty"><div className="empty-orbit">◎</div><strong>Your deliberation will appear here.</strong><p>Select a scenario and run the simulation to inspect the event sequence.</p></div>}
                </section>
              </div>
            </div>
            {run && visibleEvents === run.events.length && <div className="run-result-strip"><span className={`result-dot status-${run.runStatus}`} /><div><strong>{statusLabel(run.runStatus)}</strong><p>{run.explanation}</p></div><button className="secondary-button" onClick={() => setScreen('audit')}>Inspect full audit →</button></div>}
          </div>
        )}

        {screen === 'audit' && (
          <div className="page-content">
            <div className="page-heading"><div><div className="eyebrow">INSPECT THE OUTCOME <span> / 03</span></div><h1>Every decision has <em>a reason.</em></h1><p>Separate the engine's policy result from the run disposition, and preserve the evidence and dissent behind both.</p></div></div>
            {!run ? <div className="panel no-audit"><div className="empty-orbit">≡</div><h2>No run to audit yet</h2><p>Run a synthetic scenario to see the decision record, ballots, and provenance.</p><button className="primary-button" onClick={() => setScreen('simulate')}>Go to simulation →</button></div> : <>
              <div className="audit-hero"><div><span className="section-kicker">SYNTHETIC RUN STATUS</span><div className="audit-status"><span className={`result-dot status-${run.runStatus}`} /><h2>{statusLabel(run.runStatus)}</h2></div><p>{run.explanation}</p></div><div className="audit-decision"><span>DECISION ENGINE RESULT</span><strong>{statusLabel(run.engineDecision)}</strong><small>Evaluated from the server-compiled Governance DSL</small></div></div>
              <div className="audit-grid"><section className="panel"><div className="panel-heading"><div><span className="section-kicker">HOW THE RESULT WAS REACHED</span><h2>Phase decisions</h2></div></div><div className="audit-phase-list">{run.phases.map((phase) => <div className="audit-phase" key={phase.policyId}><div className="audit-phase-head"><span className="phase-id">{phase.policyId}</span><strong>{phase.label}</strong><span className={`decision-chip decision-${phase.decision}`}>{statusLabel(phase.decision)}</span></div><div className="tally-bar"><i style={{ width: `${phase.eligible ? (phase.approvals / phase.eligible) * 100 : 0}%` }} /><b style={{ width: `${phase.eligible ? (phase.rejections / phase.eligible) * 100 : 0}%` }} /></div><div className="tally-labels"><span><i className="key-approve" /> {phase.approvals} approve</span><span><i className="key-reject" /> {phase.rejections} object</span><span><i className="key-missing" /> {phase.missing} no vote</span></div><p>{procedureLabel(phase.procedure)} · required {phase.threshold} · {phase.valid}/{phase.eligible} valid participants</p>{phase.missing > 0 && <small>{phase.invalidOutputs} invalid outputs · {phase.abstentions} explicit abstentions</small>}{phase.dissentIds.length > 0 && <small>Dissent preserved: {phase.dissentIds.join(', ')}</small>}</div>)}</div></section>
                <div className="right-stack"><section className="panel reasons-panel"><div className="panel-heading"><div><span className="section-kicker">EXPLICIT AUDIT REASONS</span><h2>Reason codes</h2></div></div>{run.reasonCodes.map((code, index) => <div className="reason-row" key={code}><span>{String(index + 1).padStart(2, '0')}</span><strong>{code.replaceAll('_', ' ')}</strong></div>)}</section><section className="panel provenance-panel"><div className="panel-heading"><div><span className="section-kicker">SOURCE PROVENANCE</span><h2>Synthetic references</h2></div></div><p>No live source was retrieved. These IDs identify scripted evidence records in this demo.</p><div className="source-list">{Array.from(new Set(run.events.flatMap((event) => event.sourceIds ?? []))).map((id) => <div className="source-item" key={id}><strong>{id}</strong><span>{syntheticSources[id]}</span></div>)}{run.events.every((event) => !event.sourceIds?.length) && <span>No verified source recorded</span>}</div></section></div></div>
              {run.alternatives.length > 0 && <section className="panel alternatives-panel"><div className="panel-heading"><div><span className="section-kicker">PRESERVED, NOT SILENTLY DISCARDED</span><h2>Other proposals</h2></div></div>{run.alternatives.map((alternative) => <div className="alternative-row" key={alternative.id}><span className="phase-id">{alternative.id}</span><div><strong>{alternative.description}</strong><p>Proposed by {alternative.proposedBy}. Recorded but not advanced to the named-candidate vote.</p></div></div>)}</section>}
              <section className="boundary-banner"><span>ENGINE BOUNDARY</span><p>Agent outputs and evidence are scripted. The Python Governance Decision Engine evaluated the policy vote. Abstention and human review are application run statuses; no provider or production decision was involved.</p></section>
              <div className="page-actions"><span>Configuration SHA-256: <code>{hash || 'unavailable'}</code></span><button className="primary-button" onClick={exportAudit}>Export audit JSON <span>↓</span></button></div>
            </>}
          </div>
        )}
      </main>
    </div>
  )
}

function TraceItem({ event }: { event: TraceEvent }) {
  return <div className={`trace-item trace-${event.type}`}><div className="trace-marker"><span>{event.type === 'phase_open' ? '◇' : event.type === 'phase_close' ? '✓' : event.type === 'scripted_deadline' ? '⌛' : event.type === 'run_disposition' ? '◎' : event.type === 'invalid_output' ? '!' : event.type === 'abstention' ? '○' : event.type === 'alternative' ? '↗' : event.vote === 'approve' ? '+' : '−'}</span></div><div className="trace-body"><div className="trace-line"><strong>{event.title}</strong><span>#{String(event.sequence).padStart(2, '0')}</span></div><p>{event.detail}</p><div className="trace-tags">{event.policyId && <span>{event.policyId}</span>}{event.vote && <span className={`vote-tag vote-${event.vote}`}>{event.vote}</span>}{event.sourceIds?.map((source) => <span key={source}>{source}</span>)}</div></div></div>
}

export default App
