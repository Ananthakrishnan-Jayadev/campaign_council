import { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Brain,
  CheckCircle2,
  ExternalLink,
  Gavel,
  Hash,
  Mail,
  Megaphone,
  MessageSquareText,
  Palette,
  Play,
  Radar,
  Rocket,
  Search,
  ShieldCheck,
  ShoppingCart,
  Target,
  TrendingUp,
  XCircle,
} from 'lucide-react'
import './App.css'

const BASE = ''

const RESEARCH_AGENTS = [
  { name: 'Audience Analyst', displayName: 'Company Intel', icon: Brain },
  { name: 'Creative Strategist', displayName: 'Creative Angle Finder', icon: Palette },
  { name: 'Competitive Spend Analyst', displayName: 'Market Pressure', icon: TrendingUp },
  { name: 'Channel ROI Forecaster', displayName: 'Channel ROI Model', icon: BarChart3 },
  { name: 'Compliance Reviewer', displayName: 'Risk Sentinel', icon: ShieldCheck },
]

// Action agents, in the order they should render. Matches the engine's
// post-approval MCP agents (Comms is split into Slack + Email).
const ACTION_AGENTS = [
  { name: 'Meta Ads Agent', icon: Megaphone },
  { name: 'Walmart Connect Agent', icon: ShoppingCart },
  { name: 'Tracking Agent', icon: Radar },
  { name: 'Slack Agent', icon: Hash },
  { name: 'Email Agent', icon: Mail },
]

const DEFAULT_BRIEF = {
  product: 'Cold brew concentrate, 12-pack',
  objective: 'Back-to-school launch',
  totalBudget: 180000,
  durationWeeks: 6,
  proposedChannels: [
    { name: 'Meta', budget: 80000 },
    { name: 'TikTok', budget: 30000 },
    { name: 'Walmart Connect', budget: 40000 },
    { name: 'Google', budget: 30000 },
  ],
}

const initialResearch = () =>
  Object.fromEntries(
    RESEARCH_AGENTS.map(({ name }) => [
      name,
      {
        status: 'idle',
        message: 'Ready for signal',
        payload: null,
      },
    ]),
  )

const initialState = {
  runId: null,
  isRunning: false,
  research: initialResearch(),
  debate: [],
  moderator: null,
  governance: null,
  humanReview: null,
  action: {},
  stoppedReason: null,
  events: [],
}

function reducer(state, action) {
  switch (action.type) {
    case 'reset':
      return {
        ...initialState,
        research: initialResearch(),
        action: {},
      }
    case 'run-started':
      return {
        ...state,
        runId: action.runId,
        isRunning: true,
      }
    case 'event': {
      const event = action.event
      const events = [event, ...state.events].slice(0, 80)
      const nextState = {
        ...state,
        events,
      }

      if (event.phase === 'research') {
        const prior = state.research[event.agentName] ?? {
          status: 'idle',
          message: 'Ready for signal',
          payload: null,
        }

        return {
          ...nextState,
          research: {
            ...state.research,
            [event.agentName]: {
              ...prior,
              status: event.status === 'done' ? 'done' : 'searching',
              message: event.payload?.message ?? prior.message,
              payload: event.status === 'done' ? event.payload : prior.payload,
            },
          },
        }
      }

      if (event.phase === 'debate' && event.status === 'done') {
        return {
          ...nextState,
          debate: [...state.debate, event],
        }
      }

      if (event.phase === 'moderator') {
        return {
          ...nextState,
          moderator:
            event.status === 'done'
              ? event.payload
              : {
                  status: event.status,
                  message: event.payload?.message ?? 'Synthesizing recommendation',
                },
        }
      }

      if (event.phase === 'governance') {
        const isFinalGate = ['approved', 'needs_review', 'vetoed'].includes(event.status)

        return {
          ...nextState,
          governance: {
            status: event.status,
            payload: event.payload,
          },
          isRunning: isFinalGate ? false : state.isRunning,
          stoppedReason:
            event.status === 'vetoed'
              ? event.payload?.reason ?? 'Governance vetoed this campaign.'
              : state.stoppedReason,
        }
      }

      if (event.phase === 'human_review') {
        const reviewStatus = event.payload?.status ?? event.status

        return {
          ...nextState,
          humanReview: {
            status: reviewStatus,
            payload: event.payload,
          },
          // Approved -> action agents are about to run, keep the run "live".
          // Waiting/rejected -> not running.
          isRunning: reviewStatus === 'approved',
          stoppedReason:
            reviewStatus === 'rejected'
              ? event.payload?.reason
                ? `Human reviewer rejected the launch: ${event.payload.reason}`
                : 'Human reviewer rejected the launch. Campaign stopped before activation.'
              : state.stoppedReason,
        }
      }

      if (event.phase === 'action') {
        const prior = state.action[event.agentName] ?? { status: 'idle', payload: null }

        return {
          ...nextState,
          action: {
            ...state.action,
            [event.agentName]: {
              status: event.status === 'done' ? 'done' : 'running',
              payload: event.status === 'done' ? event.payload : prior.payload,
            },
          },
        }
      }

      if (event.phase === 'system' && event.status === 'done') {
        return {
          ...nextState,
          isRunning: false,
        }
      }

      return nextState
    }
    case 'run-error':
      return {
        ...state,
        isRunning: false,
        events: [
          {
            eventId: `client-${Date.now()}`,
            ts: new Date().toISOString(),
            phase: 'system',
            agentName: 'UI',
            status: 'error',
            payload: { message: action.message },
          },
          ...state.events,
        ],
      }
    default:
      return state
  }
}

function App() {
  const [company, setCompany] = useState('Northwind Coffee')
  const [brief, setBrief] = useState('Back-to-school cold brew launch with a $180K retail media plan.')
  const [forceVeto, setForceVeto] = useState(false)
  const [reviewReason, setReviewReason] = useState('')
  const [reviewError, setReviewError] = useState('')
  const [state, dispatch] = useReducer(reducer, initialState)
  const runIdRef = useRef(null)

  useEffect(() => {
    const source = new EventSource(`${BASE}/events`)

    source.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data)
        if (runIdRef.current && event.runId !== runIdRef.current) {
          return
        }
        dispatch({ type: 'event', event })
      } catch {
        dispatch({ type: 'run-error', message: 'Unable to parse an SSE message.' })
      }
    }

    source.onerror = () => {
      dispatch({ type: 'run-error', message: 'SSE connection lost. Is the engine running on port 8000?' })
    }

    return () => source.close()
  }, [])

  const researchComplete = useMemo(
    () => Object.values(state.research).filter((agent) => agent.status === 'done').length,
    [state.research],
  )
  const actionComplete = useMemo(() => {
    const items = Object.values(state.action)
    return items.length > 0 && items.every((item) => item.status === 'done')
  }, [state.action])
  const isDebateOpen = state.debate.length > 0 || Boolean(state.moderator) || Boolean(state.governance)

  async function startRun() {
    dispatch({ type: 'reset' })
    setReviewReason('')
    setReviewError('')
    runIdRef.current = null

    // "Test veto path" sends a brief the real engine actually vetoes: a budget
    // over the $250K block tier, concentrated in a single channel (>50%).
    const briefBody = forceVeto
      ? {
          ...DEFAULT_BRIEF,
          objective: brief,
          totalBudget: 300000,
          proposedChannels: [{ name: 'Meta', budget: 300000 }],
        }
      : {
          ...DEFAULT_BRIEF,
          objective: brief,
        }

    try {
      const response = await fetch(`${BASE}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ company, brief: briefBody }),
      })
      const body = await response.json()
      runIdRef.current = body.runId
      dispatch({ type: 'run-started', runId: body.runId })
    } catch {
      dispatch({ type: 'run-error', message: 'Could not start the campaign run.' })
    }
  }

  async function submitHumanReview(decision) {
    // Derive the run id defensively: reducer state, the SSE ref, or the latest
    // streamed event. This keeps Approve/Reject working even when the run is
    // being observed via the shared event stream rather than started from here
    // (otherwise a falsy state.runId silently no-ops the button).
    const runId = state.runId || runIdRef.current || state.events[0]?.runId
    if (!runId) {
      setReviewError('No active run to submit a decision for.')
      return
    }

    setReviewError('')
    try {
      const response = await fetch(`${BASE}/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          runId,
          decision,
          reason: reviewReason.trim(),
        }),
      })
      const body = await response.json()
      if (!body.ok) {
        setReviewError(body.error ?? 'Unable to submit review decision.')
      }
    } catch {
      setReviewError('Unable to submit review decision.')
    }
  }

  return (
    <main className="app-shell bg-default text-main">
      <motion.div
        aria-hidden="true"
        className="mesh-gradient"
        animate={{
          backgroundPosition: ['0% 0%, 100% 0%, 50% 100%', '18% 12%, 82% 18%, 45% 88%', '0% 0%, 100% 0%, 50% 100%'],
        }}
        transition={{ duration: 18, repeat: Infinity, ease: 'easeInOut' }}
      />
      <Header
        brief={brief}
        company={company}
        isRunning={state.isRunning}
        forceVeto={forceVeto}
        onBriefChange={setBrief}
        onCompanyChange={setCompany}
        onForceVetoChange={setForceVeto}
        onRun={startRun}
      />

      <div className="workspace">
        <section className="dashboard" aria-label="Campaign Council dashboard">
          <div className="section-heading">
            <div>
              <h2>Active Agent Workflow</h2>
              <p>Five specialist agents stream findings into a shared recommendation pipeline.</p>
            </div>
            <span className="phase-pill">
              <Activity size={16} />
              {researchComplete}/5 complete
            </span>
          </div>

          <ResearchGrid compact={isDebateOpen} key={state.runId ?? 'idle'} research={state.research} />
          <DebateStage
            debate={state.debate}
            governance={state.governance}
            humanReview={state.humanReview}
            moderator={state.moderator}
            action={state.action}
            actionComplete={actionComplete}
            onReviewDecision={submitHumanReview}
            reviewError={reviewError}
            reviewReason={reviewReason}
            onReviewReasonChange={setReviewReason}
            stoppedReason={state.stoppedReason}
          />
        </section>

        <LiveDebatePanel events={state.events} />
      </div>
    </main>
  )
}

function Header({
  brief,
  company,
  forceVeto,
  isRunning,
  onBriefChange,
  onCompanyChange,
  onForceVetoChange,
  onRun,
}) {
  return (
    <motion.header
      className="topbar"
      initial={{ opacity: 0, y: -18 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45, ease: 'easeOut' }}
    >
      <div>
        <p className="eyebrow">
          <motion.span
            className="portal-indicator"
            animate={{ scale: [1, 1.35, 1], opacity: [0.72, 1, 0.72] }}
            transition={{ duration: 1.8, repeat: Infinity, ease: 'easeInOut' }}
          />
          <Target size={15} />
          AI Deal Strike Team
        </p>
        <h1>Campaign Council command center.</h1>
        <p className="topbar-copy">
          Active agent workflow with live research states, debate trace visibility, and polished motion for the demo.
        </p>
      </div>

      <form
        className="run-card"
        onSubmit={(event) => {
          event.preventDefault()
          onRun()
        }}
      >
        <label>
          Company
          <input value={company} onChange={(event) => onCompanyChange(event.target.value)} />
        </label>
        <label>
          Campaign brief
          <textarea value={brief} onChange={(event) => onBriefChange(event.target.value)} />
        </label>
        <label className="veto-toggle">
          <input checked={forceVeto} type="checkbox" onChange={(event) => onForceVetoChange(event.target.checked)} />
          Test veto path
        </label>
        <button className="run-button" disabled={isRunning || !company.trim()} type="submit">
          <Play size={18} fill="currentColor" />
          {isRunning ? 'Research running' : 'Run council'}
        </button>
      </form>
    </motion.header>
  )
}

function ResearchGrid({ compact, research }) {
  return (
    <motion.div
      className={`research-grid ${compact ? 'is-compact' : ''}`}
      initial="hidden"
      animate="show"
      variants={{
        hidden: {},
        show: {
          transition: {
            staggerChildren: 0.1,
          },
        },
      }}
    >
      {RESEARCH_AGENTS.map((agent) => (
        <ResearchPanel compact={compact} key={agent.name} agent={agent} result={research[agent.name]} />
      ))}
    </motion.div>
  )
}

function ResearchPanel({ agent, compact, result }) {
  const Icon = agent.icon
  const payload = result.payload
  const isDone = result.status === 'done'
  const isSearching = result.status === 'searching'

  return (
    <motion.article
      className={`research-card is-${result.status} ${compact ? 'is-compact' : ''}`}
      layout
      variants={{
        hidden: { opacity: 0, y: 34, scale: 0.96 },
        show: { opacity: 1, y: 0, scale: 1 },
      }}
      transition={{ type: 'spring', stiffness: 160, damping: 20 }}
      whileHover={{
        y: -7,
        scale: 1.02,
        rotate: compact ? 0 : 1,
        transition: { type: 'spring', stiffness: 260, damping: 18 },
      }}
    >
      <div className="research-card-inner">
        <div className="research-header">
          <div className="agent-title">
            <motion.span
              className="agent-icon"
              animate={
                isSearching
                  ? {
                      scale: [1, 1.1, 1],
                      color: ['var(--color-accent)', 'var(--color-text-main)', 'var(--color-accent)'],
                    }
                  : { scale: 1, color: 'var(--color-accent)' }
              }
              transition={isSearching ? { duration: 1.15, repeat: Infinity } : { duration: 0.2 }}
            >
              <Icon size={22} />
            </motion.span>
            <div>
              <h3>{agent.displayName}</h3>
              <small>{agent.name}</small>
              <span className="status-label">
                <span className="status-dot" />
                {statusLabel(result.status)}
              </span>
            </div>
          </div>
          {isDone && <CheckCircle2 className="success-icon" size={22} />}
        </div>

        {!compact && (
          <div className="research-body">
            <AnimatePresence mode="wait">
              {!isSearching && !isDone && <IdleState key="idle" />}
              {isSearching && <SearchingState key="searching" message={result.message} />}
              {isDone && <DoneState key="done" payload={payload} />}
            </AnimatePresence>
          </div>
        )}
      </div>
    </motion.article>
  )
}

function IdleState() {
  return (
    <motion.div
      className="idle-state"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
    >
      Awaiting run signal
    </motion.div>
  )
}

function SearchingState({ message }) {
  return (
    <motion.div
      className="searching-state"
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -10 }}
      transition={{ duration: 0.25 }}
    >
      <div>
        <div className="scan-orbit">
          <Search size={24} />
        </div>
        <strong>Searching...</strong>
        <p>{message}</p>
      </div>
    </motion.div>
  )
}

function DoneState({ payload }) {
  const findings = payload?.findings ?? []
  const sources = payload?.sources ?? []
  const metrics = payload?.metrics ?? null

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -12 }}
      transition={{ duration: 0.28 }}
    >
      <motion.p className="summary" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.05 }}>
        {payload?.summary}
      </motion.p>

      {metrics ? <MetricsGrid metrics={metrics} /> : <FindingsList findings={findings} />}

      <motion.div
        className="source-row"
        initial="hidden"
        animate="show"
        variants={{
          hidden: {},
          show: { transition: { staggerChildren: 0.08, delayChildren: 0.15 } },
        }}
      >
        {sources.length > 0 ? (
          sources.map((source) => (
            <motion.a
              className="source-chip"
              href={source.url}
              key={source.url}
              rel="noreferrer"
              target="_blank"
              variants={{
                hidden: { opacity: 0, y: 8, scale: 0.94 },
                show: { opacity: 1, y: 0, scale: 1 },
              }}
            >
              <ExternalLink size={13} />
              <span>{source.title}</span>
            </motion.a>
          ))
        ) : (
          <motion.span
            className="source-chip"
            variants={{
              hidden: { opacity: 0, y: 8, scale: 0.94 },
              show: { opacity: 1, y: 0, scale: 1 },
            }}
          >
            <BarChart3 size={13} />
            <span>Modeled channel metrics</span>
          </motion.span>
        )}
      </motion.div>
    </motion.div>
  )
}

function FindingsList({ findings }) {
  return (
    <motion.ul
      className="findings-list"
      initial="hidden"
      animate="show"
      variants={{
        hidden: {},
        show: { transition: { staggerChildren: 0.06, delayChildren: 0.08 } },
      }}
    >
      {findings.map((finding) => (
        <motion.li
          key={finding}
          variants={{
            hidden: { opacity: 0, x: -10 },
            show: { opacity: 1, x: 0 },
          }}
        >
          <CheckCircle2 size={15} />
          <span>{finding}</span>
        </motion.li>
      ))}
    </motion.ul>
  )
}

function MetricsGrid({ metrics }) {
  return (
    <motion.div
      className="metric-grid"
      initial="hidden"
      animate="show"
      variants={{
        hidden: {},
        show: { transition: { staggerChildren: 0.06, delayChildren: 0.08 } },
      }}
    >
      {Object.entries(metrics).map(([channel, values]) => (
        <motion.div
          className="metric-card"
          key={channel}
          variants={{
            hidden: { opacity: 0, y: 10 },
            show: { opacity: 1, y: 0 },
          }}
        >
          <strong>
            <CountUp value={values.roi} decimals={1} />x
          </strong>
          <span>{channel} ROI</span>
          <strong>
            $<CountUp value={values.cac} />
          </strong>
          <span>CAC, n=<CountUp value={values.sampleSize} /></span>
        </motion.div>
      ))}
    </motion.div>
  )
}

function CountUp({ value, decimals = 0 }) {
  const [display, setDisplay] = useState(0)

  useEffect(() => {
    let frame = 0
    const totalFrames = 28
    const start = performance.now()

    function tick(now) {
      const elapsedFrames = Math.min(totalFrames, Math.round(((now - start) / 420) * totalFrames))
      const progress = 1 - Math.pow(1 - elapsedFrames / totalFrames, 3)
      setDisplay(value * progress)

      if (elapsedFrames < totalFrames) {
        frame = requestAnimationFrame(tick)
      }
    }

    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [value])

  return display.toLocaleString(undefined, {
    maximumFractionDigits: decimals,
    minimumFractionDigits: decimals,
  })
}

function LiveDebatePanel({ events }) {
  const debateTurns = [...events]
    .reverse()
    .filter((event) => event.phase === 'debate' && event.status === 'done')
  const latestEvent = events[0]
  const liveText = latestEvent
    ? `${latestEvent.agentName}: ${eventSummary(latestEvent)}`
    : 'Waiting for the council to begin. Research agents will brief the room before Bull and Bear enter debate.'

  return (
    <aside className="live-panel" aria-label="Live debate room">
      <div className="live-panel-header">
        <h2>
          <Activity size={16} />
          Live Briefing
        </h2>
        <span className="phase-pill">{debateTurns.length}/4 debate</span>
      </div>
      <LiveTextCard text={liveText} />
      <DebateRoom cinematic turns={debateTurns} />
    </aside>
  )
}

function DebateStage({
  debate,
  moderator,
  governance,
  humanReview,
  action,
  actionComplete,
  onReviewDecision,
  onReviewReasonChange,
  reviewError,
  reviewReason,
  stoppedReason,
}) {
  return (
    <AnimatePresence>
      {(moderator || governance || humanReview) && (
        <motion.section
          className="debate-stage"
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -12 }}
          transition={{ type: 'spring', stiffness: 150, damping: 20 }}
        >
          <div className="section-heading">
            <div>
              <h2>Debate, Synthesis, Governance</h2>
              <p>The debate room lives in the right rail; synthesis and policy land here.</p>
            </div>
            <span className="phase-pill">
              <MessageSquareText size={16} />
              {debate.length}/4 turns
            </span>
          </div>
          <div className="reasoning-grid reasoning-grid-compact">
            <ModeratorCard moderator={moderator} />
            <GovernanceGate governance={governance} stoppedReason={stoppedReason} />
          </div>
          <HumanReviewPanel
            humanReview={humanReview}
            onDecision={onReviewDecision}
            onReasonChange={onReviewReasonChange}
            reason={reviewReason}
            reviewError={reviewError}
          />
          <ActionPanel action={action} isComplete={actionComplete} />
        </motion.section>
      )}
    </AnimatePresence>
  )
}

function ActionPanel({ action, isComplete }) {
  const entries = ACTION_AGENTS.filter((agent) => action[agent.name])
  if (entries.length === 0) return null

  const doneCount = entries.filter((agent) => action[agent.name].status === 'done').length

  return (
    <motion.section
      className="action-panel"
      initial={{ opacity: 0, y: 18 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: 'spring', stiffness: 160, damping: 20 }}
    >
      <div className="section-heading">
        <div>
          <h2>Action — draft artifacts</h2>
          <p>The approved plan pushed to each system via its MCP server.</p>
        </div>
        <span className="phase-pill">
          <Rocket size={16} />
          {doneCount}/{entries.length} created
        </span>
      </div>

      <div className="action-grid">
        {entries.map((agent) => {
          const Icon = agent.icon
          const item = action[agent.name]
          const payload = item.payload
          const isDone = item.status === 'done'

          return (
            <motion.article
              className={`action-card is-${item.status}`}
              key={agent.name}
              layout
              initial={{ opacity: 0, y: 14, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              transition={{ type: 'spring', stiffness: 200, damping: 20 }}
            >
              <div className="action-card-head">
                <span className="agent-icon">
                  <Icon size={20} />
                </span>
                <div>
                  <h3>{payload?.system || agent.name}</h3>
                  <small>{agent.name}</small>
                </div>
                {isDone ? (
                  <CheckCircle2 className="success-icon" size={20} />
                ) : (
                  <span className="status-dot" />
                )}
              </div>

              {isDone ? (
                <div className="action-card-body">
                  <strong>{payload?.title}</strong>
                  {payload?.preview && <p className="action-preview">{payload.preview}</p>}
                  {payload?.artifactId && <span className="artifact-chip">{payload.artifactId}</span>}
                </div>
              ) : (
                <p className="action-running">Executing…</p>
              )}
            </motion.article>
          )
        })}
      </div>

      {isComplete && (
        <motion.div
          className="launch-banner"
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.3 }}
        >
          <Rocket size={18} />
          Campaign launched — all drafts ready for review.
        </motion.div>
      )}
    </motion.section>
  )
}

function LiveTextCard({ text }) {
  const [displayText, setDisplayText] = useState('')

  useEffect(() => {
    let index = 0
    const timer = window.setInterval(() => {
      index += 1
      setDisplayText(text.slice(0, index))
      if (index >= text.length) {
        window.clearInterval(timer)
      }
    }, 14)

    return () => window.clearInterval(timer)
  }, [text])

  return (
    <motion.section
      className="live-text-card"
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28 }}
    >
      <span className="live-dot" />
      <p>{displayText}</p>
    </motion.section>
  )
}

function DebateRoom({ cinematic = false, large = false, turns }) {
  return (
    <section
      className={`debate-room ${large ? 'debate-room-large' : ''} ${cinematic ? 'debate-room-cinematic' : ''}`}
      aria-label="Debate room"
    >
      <div className="debate-room-header">
        <span>Debate Room</span>
        <small>{turns.length}/4 turns</small>
      </div>
      {turns.length === 0 ? (
        <p className="empty-debate">Bull and Bear arguments will appear here after research.</p>
      ) : (
        <motion.div className="debate-turns" layout>
          {turns.map((turn, index) => (
            <motion.article
              className={`debate-bubble debate-${turn.payload.speaker.toLowerCase()}`}
              key={turn.eventId}
              layout
              initial={{ opacity: 0, y: 26, scale: 0.94, filter: 'blur(8px)' }}
              animate={{ opacity: 1, y: 0, scale: 1, filter: 'blur(0px)' }}
              transition={{
                delay: index * 0.18,
                type: 'spring',
                stiffness: 170,
                damping: 19,
                filter: { duration: 0.22 },
              }}
            >
              <div>
                <strong>{turn.payload.speaker}</strong>
                <span>Round {turn.payload.round}</span>
              </div>
              <p>{turn.payload.argument}</p>
            </motion.article>
          ))}
        </motion.div>
      )}
    </section>
  )
}

function ModeratorCard({ moderator }) {
  const isDone = moderator?.recommendation
  const channels = moderator?.plan?.channels ?? []
  const totalBudget = channels.reduce((sum, channel) => sum + (channel.budget || 0), 0) || 1

  return (
    <motion.section
      className="moderator-card"
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28 }}
    >
      <div className="card-kicker">
        <Gavel size={16} />
        Moderator
      </div>
      {!moderator ? (
        <p className="empty-panel">Waiting for the debate to finish.</p>
      ) : !isDone ? (
        <div className="synthesis-state">
          <div className="scan-orbit">
            <Gavel size={24} />
          </div>
          <strong>{moderator.message}</strong>
        </div>
      ) : (
        <motion.div initial="hidden" animate="show" variants={{ hidden: {}, show: { transition: { staggerChildren: 0.08 } } }}>
          <motion.div className="moderator-popup" variants={revealVariant}>
            <span className="reporter-badge">Report Issued</span>
            <h3>Reason for recommendation</h3>
            <p>{moderator.rationale}</p>
          </motion.div>
          <motion.div className="recommendation-row" variants={revealVariant}>
            <span>{formatRecommendation(moderator.recommendation)}</span>
            <strong>
              <CountUp value={moderator.confidence} />%
            </strong>
          </motion.div>
          <motion.div className="channel-bars" variants={revealVariant}>
            {channels.map((channel) => (
              <div className="channel-row" key={channel.name}>
                <span>{channel.name}</span>
                <div>
                  <motion.i
                    initial={{ width: 0 }}
                    animate={{ width: `${Math.max(12, (channel.budget / totalBudget) * 100)}%` }}
                    transition={{ duration: 0.45, ease: 'easeOut' }}
                  />
                </div>
                <strong>${Math.round(channel.budget / 1000)}K</strong>
              </div>
            ))}
          </motion.div>
          <motion.p className="gating-note" variants={revealVariant}>
            Gate: {moderator.plan?.gating}
          </motion.p>
        </motion.div>
      )}
    </motion.section>
  )
}

function HumanReviewPanel({ humanReview, onDecision, onReasonChange, reason, reviewError }) {
  const isWaiting = humanReview?.status === 'waiting'
  const isApproved = humanReview?.status === 'approved'

  return (
    <AnimatePresence>
      {humanReview && (
        <motion.section
          className="human-review-panel"
          initial={{ opacity: 0, y: 18, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -12 }}
          transition={{ type: 'spring', stiffness: 170, damping: 18 }}
        >
          <div>
            <div className="card-kicker">
              <ShieldCheck size={16} />
              Human Review
            </div>
            <h3>{isWaiting ? 'Approval required before launch' : isApproved ? 'Approved by reviewer' : 'Rejected by reviewer'}</h3>
            <p>{humanReview.payload?.recommendationSummary}</p>
          </div>

          {isWaiting && (
            <div className="review-controls">
              <label>
                Rejection reason
                <input
                  placeholder="One line reason if rejecting"
                  value={reason}
                  onChange={(event) => onReasonChange(event.target.value)}
                />
              </label>
              <div className="review-actions">
                <button className="approve-button" type="button" onClick={() => onDecision('approve')}>
                  <CheckCircle2 size={17} />
                  Approve
                </button>
                <button
                  className="reject-button"
                  disabled={!reason.trim()}
                  type="button"
                  onClick={() => onDecision('reject')}
                >
                  <XCircle size={17} />
                  Reject
                </button>
              </div>
              {reviewError && <p className="review-error">{reviewError}</p>}
            </div>
          )}
        </motion.section>
      )}
    </AnimatePresence>
  )
}

function GovernanceGate({ governance, stoppedReason }) {
  const checks = governance?.payload?.checks ?? []
  const isVetoed = governance?.status === 'vetoed'
  const isNeedsReview = governance?.status === 'needs_review'

  return (
    <motion.section
      className={`governance-gate ${isVetoed ? 'is-vetoed' : ''}`}
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28 }}
    >
      <div className="card-kicker">
        <ShieldCheck size={16} />
        Governance
      </div>
      {!governance ? (
        <p className="empty-panel">Policy checks will run after synthesis.</p>
      ) : governance.status === 'started' ? (
        <div className="synthesis-state">
          <div className="scan-orbit">
            <ShieldCheck size={24} />
          </div>
          <strong>{governance.payload?.message ?? 'Running policy checks'}</strong>
        </div>
      ) : (
        <motion.div initial="hidden" animate="show" variants={{ hidden: {}, show: { transition: { staggerChildren: 0.2 } } }}>
          <div className="policy-checks">
            {checks.map((check) => (
              <motion.div className="policy-check" key={check.name} variants={revealVariant}>
                {check.result === 'pass' ? <CheckCircle2 size={18} /> : <AlertTriangle size={18} />}
                <div>
                  <strong>{check.name}</strong>
                  <span>{check.detail}</span>
                </div>
              </motion.div>
            ))}
          </div>
          <motion.div
            className={`verdict ${isVetoed ? 'verdict-veto' : 'verdict-review'}`}
            variants={{
              hidden: { opacity: 0, scale: 0.9 },
              show: { opacity: 1, scale: 1, transition: { type: 'spring', stiffness: 190, damping: 16 } },
            }}
          >
            <strong>{isVetoed ? 'Vetoed' : isNeedsReview ? 'Needs human review' : 'Approved'}</strong>
            <span>{governance.payload?.reason}</span>
          </motion.div>
          {stoppedReason && <p className="stopped-note">{stoppedReason}</p>}
        </motion.div>
      )}
    </motion.section>
  )
}

function eventSummary(event) {
  if (event.phase === 'debate' && event.payload?.argument) {
    return `Round ${event.payload.round}: ${event.payload.argument}`
  }

  if (event.phase === 'moderator' && event.payload?.recommendation) {
    return `${formatRecommendation(event.payload.recommendation)} at ${event.payload.confidence}% confidence`
  }

  if (event.phase === 'governance' && event.payload?.decision) {
    return `${event.payload.decision}: ${event.payload.reason}`
  }

  if (event.phase === 'action' && (event.payload?.title || event.payload?.system)) {
    return `${event.payload.system ?? ''} ${event.payload.title ?? ''}`.trim()
  }

  return event.payload?.message ?? event.payload?.summary ?? event.payload?.decision ?? 'payload received'
}

function formatRecommendation(value) {
  return value?.replaceAll('_', ' ') ?? 'Synthesizing'
}

const revealVariant = {
  hidden: { opacity: 0, y: 10 },
  show: { opacity: 1, y: 0 },
}

function statusLabel(status) {
  if (status === 'done') return 'Done'
  if (status === 'searching') return 'Searching'
  return 'Idle'
}

export default App
