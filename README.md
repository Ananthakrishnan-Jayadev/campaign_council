# Campaign Council

A **Continuum-powered multi-agent system** that turns a one-paragraph campaign
brief into a defensible, ready-to-execute retail-media plan — researched against
live data, stress-tested by an adversarial debate, governed by hard policy,
approved by one human, and pushed out as real draft artifacts across ad and
comms platforms.

Fourteen specialized agents do the research and the arguing, deterministic code
enforces budget and brand-safety policy, a human approves once, and five action
agents create the draft campaigns — every step streamed live over SSE so the
full chain of reasoning is observable and auditable.

**Worked example.** *Northwind* wants a back-to-school launch for a product, with
a fixed budget split across Meta, TikTok, Walmart Connect, and Google. Campaign
Council takes that brief and returns a researched, debated, policy-cleared
channel plan plus draft campaigns ready for a human to ship.

---

## Architecture at a glance

```
 Brief ──▶ Research swarm (5, parallel) ──▶ Debate (Bull vs Bear, 2 rounds)
            │                                       │
            ▼                                       ▼
       research packet ───────────────────▶  Moderator (synthesis + plan)
                                                    │
                                                    ▼
                                    Governance (deterministic policy + LLM narration)
                                                    │
                          approved │ needs_review │ vetoed
                                    │        │
                                    │        ▼
                                    │   Human review  ──reject──▶ stop (reason recorded)
                                    │        │ approve
                                    ▼        ▼
                          Action (5 MCP agents, parallel): Meta · Walmart · Tracking · Slack · Email
```

- **Engine** — Python / FastAPI, serves an SSE event stream and the `/run` &
  `/approve` endpoints (`engine/`).
- **Reasoning agents** — nine [shyftlabs-continuum](https://github.com/shyftlabs/continuum)
  `BaseAgent`s driven through the Smart Gateway.
- **Action agents** — five deterministic agents that call dedicated **MCP**
  stdio servers (`mcp/`).
- **UI** — a React/Vite dashboard (`ui/`) that renders the live event stream.

---

## 1. Set up Continuum (the runtime)

Campaign Council runs **on top of** `shyftlabs-continuum` and imports it directly
(`orchestrator.agent`, `orchestrator.core.container`, …). Set Continuum up first;
the engine runs inside Continuum's virtualenv.

> **Requirements:** Python 3.13+ and Docker (for Redis · Milvus/Qdrant · Langfuse).

```bash
git clone https://github.com/shyftlabs/continuum.git
cd continuum
python3.13 -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.template .env        # add your provider key(s) — see Configuration below
docker compose up -d         # Redis · Milvus/Qdrant · Langfuse
```

> On **Windows (PowerShell)** activate with `.venv\Scripts\Activate.ps1` instead
> of `source .venv/bin/activate`.

Docker is only required for the optional **memory** feature (Milvus/Qdrant +
Langfuse). The core `/run → /approve → action` flow works without it.

---

## 2. Set up Campaign Council

Clone this repository **next to** the `continuum/` folder and install its
dependencies **into Continuum's virtualenv** (the one you just activated) — that
venv is what makes `import orchestrator …` resolve.

```bash
# from the directory that contains continuum/
git clone https://github.com/shyftlabs/hackathon-ai-hub-autopilot
cd hackathon-ai-hub-autopilot

# IMPORTANT: keep Continuum's .venv active, then install the engine deps into it
pip install -r requirements.txt
```

`requirements.txt` (engine + MCP):

```
fastapi · uvicorn · sse-starlette · httpx · pydantic · python-dotenv · fastmcp
```

Then install the UI (needs Node 18+):

```bash
cd ui
npm install
cd ..
```

### Configure `.env`

Copy the template and fill in your keys:

```bash
cp .env.template .env
```

| Variable | Purpose |
|---|---|
| `SMART_GATEWAY_URL` | Continuum Smart Gateway base URL (e.g. `https://continuum.shyftops.io/v1`) |
| `SMART_GATEWAY_API_KEY` | Your gateway API key — **required** for the LLM agents |
| `SERPER_API_KEY` | [Serper](https://serper.dev) key — grounds the 4 search agents (empty = those agents degrade to a stub) |
| `RESEARCH_MODEL` / `DEBATE_MODEL` / `MODERATOR_MODEL` / `GOVERNANCE_MODEL` / `ACTION_MODEL` | Per-role model strings routed by the gateway (default `gemini/gemini-2.5-flash`) |
| `MEMORY_ENABLED` | `true` to record human decisions to Continuum's shared memory (needs Milvus + embedder; degrades gracefully if off/unreachable) |
| `ENABLE_DECISION_MEMORY_RETRIEVAL` | `true` lets the Moderator search past decisions before synthesizing (off by default) |
| `DEBATE_HANDOFF_ENABLED` | `true` lets a debater delegate back to one research agent mid-debate (off by default) |
| `RESEARCH_QUERY_PLANNER_ENABLED` | `true` plans a tailored Serper query per agent in one batched call (off by default) |
| `DEMO_MODE=canned` | Replays a recorded event sequence with no external calls (for demos) |

> Never commit `.env` — it's git-ignored.

---

## 3. Run it (two terminals)

The MCP servers are spawned automatically by the engine over stdio, so you only
need **two** processes: the engine and the UI.

**Terminal 1 — the engine** (with Continuum's `.venv` active):

```bash
uvicorn engine.server:app --host 0.0.0.0 --port 8000 --reload
# (or: python -m engine.server)
```

**Terminal 2 — the UI:**

```bash
cd ui
npm run dev          # Vite dev server on http://localhost:5173
```

Open **http://localhost:5173**. The UI proxies `/run`, `/approve`, and `/events`
to the engine on `:8000` (see `ui/vite.config.js`), so no extra config is needed.

### Driving it from the API (curl / PowerShell)

```powershell
# Start a run
$body = @{ company = "Northwind"; brief = @{ product="Cold brew concentrate, 12-pack"; objective="Back-to-school launch"; totalBudget=180000; durationWeeks=6; proposedChannels=@(@{name="Meta";budget=80000},@{name="TikTok";budget=30000},@{name="Walmart Connect";budget=40000},@{name="Google";budget=30000}) } } | ConvertTo-Json -Depth 5
$r = Invoke-RestMethod -Uri http://localhost:8000/run -Method Post -ContentType 'application/json' -Body $body

# Approve (or reject) the human-review gate
$ap = @{ runId = $r.runId; decision = "approve"; reason = "clean compliance profile" } | ConvertTo-Json
Invoke-RestMethod -Uri http://localhost:8000/approve -Method Post -ContentType 'application/json' -Body $ap

# Watch the live stream
curl.exe -N http://localhost:8000/events
```

---

## Project workflow

A brief comes in and flows through five phases. Every step is emitted live over
SSE in order, so the whole run is observable.

**1. Input.** A brief (`product`, `objective`, `totalBudget`, `durationWeeks`,
`proposedChannels`) is `POST`ed to `/run` and kicks off the pipeline.

**2. Research swarm — 5 agents, RAG-shaped, in parallel.** Each agent **grounds
first**, then reasons over that grounding (it never answers from training data
alone). Four ground in live **Serper** web search; the Channel ROI Forecaster
grounds in a historical **CAC table**. Results merge into one **research
packet**. A failure in any one agent is isolated and does not stop the others.

**3. Debate — Bull vs Bear, grounded in the packet.** Two agents argue over the
packet for two rounds each, in sequence (Bull R1 → Bear R1 → Bull R2 → Bear R2).
In round 2 each side must quote/paraphrase the opponent before countering. The
packet is their only evidence.

**4. Moderator — synthesis into a verdict + plan.** The Moderator reads the full
transcript plus the packet and produces a structured verdict: a recommendation, a
confidence score, a rationale citing specific debate moments, and a concrete
**channel budget plan** that sums to the total budget.

**5. Governance + human review.** The Compliance Gatekeeper runs **deterministic
policy first** (code is authoritative): budget tiers (auto ≤ \$150K /
needs-review ≤ \$250K / block > \$250K), a 50% channel-concentration cap, and a
**severity-tiered** brand-safety scan over the Compliance Reviewer's findings
(genuine *blockers* veto; routine *advisories* route to human review, not a
veto). The Gatekeeper LLM only narrates — it never decides. The result is
`approved`, `needs_review`, or `vetoed`. On `needs_review` the run **pauses for a
human**; on reject the human can give a one-line reason. A veto short-circuits
the run.

**6. Action — 5 MCP agents create the drafts, in parallel.** On approval, five
action agents run concurrently, each calling its own MCP server to produce a
realistic draft artifact from the approved plan.

---

## The 14 agents

Nine **reasoning** agents are Continuum `BaseAgent`s (LLM-driven through the
Smart Gateway). Five **action** agents are deterministic — they call MCP servers
and run no LLM, which keeps the execution stage fast and failure-resistant.

### Reasoning agents (Continuum `BaseAgent` × 9)

| Agent | Phase | What it does | Grounding |
|---|---|---|---|
| **Audience Analyst** | research | Characterizes the target audience — demographics, behaviors, channel affinities, seasonal triggers | Serper search |
| **Creative Strategist** | research | Identifies creative direction, format mix, and channel-native conventions | Serper search |
| **Competitive Spend Analyst** | research | Reads competitor activity, share-of-voice, CPM trends, seasonal pullbacks | Serper search |
| **Channel ROI Forecaster** | research | Quotes CAC/ROI per channel and forecasts returns for the mix | Historical CAC table (2024-Q2 internal benchmarks) |
| **Compliance Reviewer** | research | Flags FTC / brand-safety / claim-substantiation concerns, graded **blocker** vs **advisory** | Serper search |
| **Bull** | debate | Argues for full-scale commitment, grounded only in the packet | research packet |
| **Bear** | debate | Argues for caution, grounded only in the packet; round 2 must rebut Bull | research packet |
| **Moderator** | synthesis | Synthesizes the debate into a recommendation, confidence, rationale, and channel budget plan | transcript + packet (+ optional decision memory) |
| **Compliance Gatekeeper** | governance | **Narrates** the deterministic policy verdict in plain language (the decision is made by code, not the LLM) | policy result |

**Every reasoning agent** is built the same way: a Continuum `BaseAgent` with
`name`, `instructions`, `model`, and a Pydantic `output_schema`; executed by one
shared `AgentRunner`; run **stateless** (`AgentMemoryConfig(search_memories=False,
store_memories=False)`) and **session-less** (`AgentConfig(log_to_session=False,
session_history_turns=0)`). Continuum returns a validated
`response.structured_output`, so each agent yields typed data, not free text. If
Continuum is unreachable at runtime, the agent degrades to `engine.llm` so the
demo still produces output.

### Action agents (MCP-backed × 5)

| Agent | System | MCP server | Produces |
|---|---|---|---|
| **Meta Ads Agent** | Meta | `mcp/meta_ads_mcp.py` | Draft Meta campaign (campaign id, draft URL, audience summary) |
| **Walmart Connect Agent** | Walmart Connect | `mcp/walmart_connect_mcp.py` | Draft Walmart Connect campaign (campaign id, placements, creative specs, SKU mapping) |
| **Tracking Agent** | Tracking | `mcp/tracking_mcp.py` | UTM scheme, pixel config, BI registration id |
| **Slack Agent** | Slack | `mcp/comms_mcp.py` (`slack_create_channel`) | Internal Slack coordination channel |
| **Email Agent** | Email | `mcp/comms_mcp.py` (`gmail_draft_email`) | Gmail launch-brief draft, including a "Pre-flight legal review" section sourced from the Compliance Reviewer's findings |

Each action agent calls its tool via `engine/mcp_client.py`, which spawns the MCP
server as a subprocess, performs the MCP `initialize` handshake, invokes
`tools/call`, and returns the structured result.

---

## How a task flows agent → agent

1. **`/run`** receives the brief and starts an async run with a fresh `runId`.
   `engine/server.py` emits a `system:started` event.
2. **Research** — `run_research` builds a Continuum-shaped **parallel swarm** of
   the 5 research agents. Each grounds (Serper or CAC), then reasons. Per-member
   `started`/`done` events stream as agents finish independently. The 5 results
   merge (`MergeStrategy.STRUCTURED_DICT`) into the **research packet**.
3. **Debate** — `run_debate` runs Bull/Bear sequentially over 4 turns. Each turn
   receives the packet + the transcript-so-far. Turns stream as `debate:done`
   events. *(Optional: a debater may hand off to one research agent to fill a gap
   — see Optional features.)*
4. **Moderator** — `run_moderator` passes the full transcript + packet to the
   Moderator, which returns the structured verdict + channel plan
   (`moderator:done`).
5. **Governance** — `run_governance` calls `engine/policy.py` (deterministic
   `evaluate_policy` + `decide`) to set the decision, then the Gatekeeper agent
   narrates it. Emits `governance:<decision>`. On `needs_review` it also emits
   `human_review:waiting` and the run **pauses** on an `asyncio.Event`.
6. **Human review** — `POST /approve {runId, decision, reason?}` releases the
   gate. The decision (and reason) are written to Continuum's shared **memory**
   (best-effort), then either the run proceeds to action (approve) or stops with
   the reason recorded (reject).
7. **Action** — `run_action` runs the 5 action agents in parallel; each calls its
   MCP server and emits `action:started`/`action:done` with its artifact. The
   Compliance Reviewer's findings are threaded into the **Email Agent** only.
8. **`system:done`** closes the run.

All events share one envelope — `{eventId, ts, runId, phase, agentName, status,
payload}` — defined once in `shared/events.py` and consumed verbatim by the UI.

---

## Continuum features used

Every reasoning agent is built on **shyftlabs-continuum**. The features used
explicitly:

- **`BaseAgent`** (`orchestrator.agent.BaseAgent`) — each of the nine reasoning
  agents is constructed with `name`, `instructions`, `model`, and
  `output_schema`.
- **`AgentRunner`** (`orchestrator.agent.runner.AgentRunner`) — one shared,
  stateless runner executes every agent call via `runner.run(agent, prompt)`.
- **Smart Gateway routing** — model calls go through the Continuum Smart Gateway
  (`SMART_GATEWAY_URL`), which routes each role's model string to a provider.
- **Structured output** — each agent declares a Pydantic `output_schema`, and
  Continuum returns a validated `response.structured_output` object (typed
  verdicts, findings, arguments) instead of free-form text.
- **`AgentMemoryConfig`** — all agents run **stateless / memory-less** by default
  (`search_memories=False, store_memories=False`); the Moderator can optionally
  search shared decision memory.
- **`AgentConfig`** — all agents run **session-less** (`log_to_session=False,
  session_history_turns=0`).
- **Agent-name contract** — Continuum's `BaseAgent` requires names to match
  `[A-Za-z0-9_-]+`; human-readable display names are slugged before being passed
  to Continuum, while the original names are kept for the event stream.
- **Continuum-shaped parallel swarm** — the research and action phases fan agents
  out concurrently and merge their outputs with a structured-dict merge strategy,
  following Continuum's parallel-agent / merge-strategy pattern.
- **Handoff (debate → research)** — built on Continuum's `Handoff` concept: a
  debate agent can delegate mid-conversation to a named research agent to fill a
  specific gap, and control returns to the debate with the new finding folded in
  (a `return_to_parent`-style round trip). Engine-orchestrated so it stays
  deterministic and reuses the existing event stream.
- **Memory writes via `memory_client`** (`orchestrator.memory`) — every human
  approval or rejection is recorded as a natural-language entry in shared scope,
  with metadata (decision, budget, recommendation, confidence). This produces an
  institutional audit trail of how decisions were made and where humans overruled
  the AI. Degrades gracefully: if memory is disabled or unreachable, the run logs
  a warning and proceeds.
- **Optional memory retrieval** — the Moderator can be configured to search past
  decisions before synthesizing (`ENABLE_DECISION_MEMORY_RETRIEVAL=true`). Off by
  default for predictable demo behavior; on in production this gives the system
  genuine institutional learning.

---

## What Campaign Council produces

Each run produces more than a plan. The full event stream — research findings
with cited sources, debate transcript with grounded counter-arguments, moderator
rationale that references specific debate moments, deterministic governance
verdict, human decision with reason — is a complete audit trail of *how* the plan
was reached, recorded as it was decided.

- **Approved** campaigns produce five draft artifacts (Meta, Walmart Connect,
  tracking, Slack, email) ready for a human to review and ship.
- **Rejected** campaigns record the reason in shared memory, available to the
  Moderator on future runs (when retrieval is enabled).
- **Vetoed** campaigns stop cleanly at governance with the failing check named.

---

## Optional features

All off by default; each leaves the core workflow unchanged.

- **Debate → research handoff** (`DEBATE_HANDOFF_ENABLED`) — mid-debate, a
  debater that hits a data gap delegates to one named research agent; the new
  finding is folded into the packet for the remaining turns and the Moderator.
- **Query planner** (`RESEARCH_QUERY_PLANNER_ENABLED`) — one batched LLM call
  writes a tailored Serper query per research agent (with per-agent fallback to
  the built-in templates).
- **Decision memory + retrieval** (`MEMORY_ENABLED`,
  `ENABLE_DECISION_MEMORY_RETRIEVAL`) — see Continuum features above.
- **Canned mode** (`DEMO_MODE=canned`) — replays a recorded event sequence with
  realistic pacing and no external calls; the UI can't tell the difference.

---

## API reference

| Method | Endpoint | Body | Returns |
|---|---|---|---|
| `GET` | `/health` | — | `{status, mode}` |
| `GET` | `/events` | — | SSE stream (`text/event-stream`); broadcasts all events, UI filters by `runId` |
| `POST` | `/run` | `{company, brief}` | `{runId, started}` |
| `POST` | `/approve` | `{runId, decision: "approve"\|"reject", reason?}` | `{ok}` |

The canonical event/payload schema lives in `shared/events.py` and is documented
in `md files/CONTRACT.md`.

---

## Project layout

```
engine/                FastAPI engine + orchestrator
  server.py            /health · /events (SSE) · /run · /approve
  orchestrator.py      sequences the phases (research → debate → … → action)
  policy.py            deterministic governance (budget tiers, concentration, brand-safety tiers)
  memory.py            decision-memory writes via Continuum's memory_client
  config.py            env-driven model selection + feature flags
  llm.py               fallback LLM path when Continuum is unreachable
  mcp_client.py        stdio JSON-RPC client for the MCP servers
  event_adapter.py     EventStream — emits the canonical envelope
  agents/              swarm.py · research.py · debate.py · moderator.py · gatekeeper.py · action.py
  tools/               serper.py (web search) · cac.py (CAC table)
mcp/                   meta_ads · walmart_connect · tracking · comms  (FastMCP stdio servers)
shared/                events.py (schema) · fake_stream.py (scripted demo stream)
ui/                    React/Vite dashboard (proxies to :8000)
md files/              CONTRACT.md and task notes
```
