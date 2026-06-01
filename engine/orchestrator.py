"""Orchestrator for Campaign Council agent workflow.

This module sequences the 13 agents across phases:
1. Research (5 parallel agents)
2. Debate (Bull, Bear - 2 rounds each)
3. Moderator (synthesis)
4. Governance (Compliance Gatekeeper)
5. Action (4 parallel agents, only on approve)
"""

import asyncio
import time
from typing import Dict, List, Any

from engine.config import (
    model_for,
    DEBATE_HANDOFF_ENABLED,
    RESEARCH_QUERY_PLANNER_ENABLED,
)
from engine.event_adapter import EventStream
from .agents.research import (
    build_research_swarm,
    plan_research_queries,
    resolve_research_target,
    run_research_followup,
)
# Debate / moderator / gatekeeper imports happen lazily inside their runners
# to keep module import time fast and avoid circulars while wiring CP3.
from .agents.action import (
    MetaAdsAgent,
    WalmartConnectAgent,
    TrackingAgent,
    SlackAgent,
    EmailAgent,
)


async def run_research(brief: Dict[str, Any], stream: EventStream) -> Dict[str, Dict[str, Any]]:
    """Run the 5-agent research swarm in parallel via the swarm framework.

    Per-member `started` and `done` events are emitted from inside the swarm
    so the UI sees agents finish independently (not in lockstep). One agent's
    failure or schema violation is captured as `_error` in its result and
    does NOT bring down the run.

    Returns:
        Dict mapping agent name -> result dict (summary/findings/sources,
        plus optional metrics for the Forecaster).
    """
    # Stagger started events ~150ms apart so the live trace paces well on
    # camera. Each on_started runs inside its own gather'd task, so the
    # sleeps are cooperative — they don't serialize the actual agent work.
    _start_counter = {"i": 0}

    async def on_started(agent) -> None:
        idx = _start_counter["i"]
        _start_counter["i"] += 1
        await asyncio.sleep(0.15 * idx)
        await stream.emit_research_started(
            agent.name, f"Analyzing — {agent.name.lower()}"
        )

    async def on_done(agent, result: Dict[str, Any], elapsed: float) -> None:
        err = result.get("_error") if isinstance(result, dict) else None
        await stream.emit_research_done(
            agent.name,
            result.get("summary", "") if isinstance(result, dict) else "",
            result.get("findings", []) if isinstance(result, dict) else [],
            result.get("sources", []) if isinstance(result, dict) else [],
            metrics=result.get("metrics") if isinstance(result, dict) else None,
            elapsed=elapsed,
            error=err,
        )

    swarm = build_research_swarm(on_started=on_started, on_done=on_done)

    # Optional feature (default OFF): plan per-agent search queries with one
    # batched LLM call. On any failure / disabled, the swarm runs with no
    # planned_queries and each agent uses its built-in template — unchanged.
    swarm_context: Dict[str, Any] = {"brief": brief}
    if RESEARCH_QUERY_PLANNER_ENABLED:
        try:
            planned = await plan_research_queries(brief)
        except Exception:  # noqa: BLE001 — planner is best-effort
            planned = {}
        if planned:
            swarm_context["planned_queries"] = planned
            await stream.emit("research", "Query Planner", "running", {
                "message": "Planned per-agent search queries",
                "plannedQueries": planned,
            })

    t0 = time.perf_counter()
    swarm_output = await swarm.run(swarm_context)
    total = time.perf_counter() - t0

    timings = swarm_output.get("timings", {})
    slowest = max(timings.values()) if timings else 0.0
    await stream.emit("research", "Research Swarm", "running", {
        "message": "Research swarm complete",
        "totalSec": round(total, 3),
        "slowestSec": round(slowest, 3),
        "timings": timings,
        "errors": swarm_output.get("errors", {}),
    })

    return swarm_output["results"]


async def _handle_debate_handoff(
    request: Dict[str, Any],
    speaker: str,
    round_num: int,
    research_results: Dict[str, Dict[str, Any]],
    brief: Dict[str, Any] | None,
    stream: EventStream,
) -> None:
    """Optional feature: a debater delegates back to a research agent mid-debate.

    Continuum-style handoff, orchestrated by the engine so it stays deterministic
    and reuses the existing event types. The fetched finding is injected into
    `research_results` under a distinct key so SUBSEQUENT debate turns and the
    moderator can see it (the original research entries are never overwritten).

    Fully defensive: ANY failure here is swallowed so the debate proceeds
    exactly as it would without the feature.
    """
    try:
        if not isinstance(request, dict):
            return
        target = (request.get("target_agent") or "").strip()
        gap = (request.get("gap") or "").strip()
        query = (request.get("query") or "").strip()

        canonical = resolve_research_target(target)
        if canonical is None:
            # Unknown/empty target — log a no-op handoff and move on.
            if target:
                await stream.emit("debate", speaker, "handoff", {
                    "speaker": speaker,
                    "round": round_num,
                    "targetAgent": target,
                    "status": "ignored",
                    "message": f"{speaker} requested unknown researcher '{target}'",
                })
            return

        label = f"{canonical} (↩ {speaker} R{round_num} follow-up)"

        # Announce on the debate timeline. This is an additive event status;
        # UIs that don't recognize "handoff" simply ignore it.
        await stream.emit("debate", speaker, "handoff", {
            "speaker": speaker,
            "round": round_num,
            "targetAgent": canonical,
            "gap": gap,
            "query": query,
            "message": f"{speaker} hands off to {canonical}: {gap or query}",
        })

        # Reuse the standard research events so the UI renders the follow-up
        # natively as a research agent doing work.
        await stream.emit_research_started(label, f"Follow-up for {speaker} — {gap or query}")
        t0 = time.perf_counter()
        _name, result = await run_research_followup(canonical, query, brief)
        elapsed = time.perf_counter() - t0

        if not isinstance(result, dict):
            await stream.emit_research_done(
                label, "Follow-up returned no data.", [], [],
                elapsed=elapsed, error="no result",
            )
            return

        await stream.emit_research_done(
            label,
            result.get("summary", ""),
            result.get("findings", []),
            result.get("sources", []),
            metrics=result.get("metrics"),
            elapsed=elapsed,
            error=result.get("_error"),
        )

        # Make the new evidence visible to later turns + the moderator.
        research_results[label] = result
    except Exception as e:  # noqa: BLE001 — a handoff must never break the debate
        try:
            await stream.emit("debate", speaker, "handoff", {
                "speaker": speaker,
                "round": round_num,
                "status": "error",
                "error": f"{type(e).__name__}: {e}",
            })
        except Exception:  # noqa: BLE001
            pass


async def run_debate(
    research_results: Dict[str, Dict[str, Any]],
    stream: EventStream,
    brief: Dict[str, Any] | None = None,
) -> List[Dict[str, Any]]:
    """Run the debate sequentially: Bull r1, Bear r1, Bull r2, Bear r2.

    Each turn receives the research packet + transcript-so-far. In round 2
    the agent prompt requires the LLM to quote/paraphrase the opponent's
    prior argument before countering (see agents/debate.py).
    """
    from .agents.debate import build_bull, build_bear, DebateArgument

    debate_transcript: List[Dict[str, Any]] = []
    sequence = [("Bull", 1), ("Bear", 1), ("Bull", 2), ("Bear", 2)]

    bull = build_bull()
    bear = build_bear()

    for speaker, round_num in sequence:
        await stream.emit_debate_started(speaker, round_num)

        context = {
            "brief": brief or {},
            "research": research_results,
            "transcript": list(debate_transcript),  # snapshot
            "round": round_num,
            "speaker": speaker,
        }

        agent = bull if speaker == "Bull" else bear
        turn_result = await agent.run(context)

        if isinstance(turn_result, dict) and "_error" in turn_result:
            argument = (
                f"[{speaker} fell back — {turn_result['_error'][:60]}] "
                f"Maintaining {'aggressive' if speaker == 'Bull' else 'cautious'} position."
            )
        else:
            argument = (turn_result or {}).get("argument") or "(no argument produced)"

        debate_transcript.append({
            "speaker": speaker,
            "round": round_num,
            "argument": argument,
        })
        await stream.emit_debate_done(speaker, round_num, argument)

        # Optional feature (default OFF): if this turn requested research to
        # fill a gap, run that one researcher now and fold the result into the
        # packet so later turns + the moderator can use it. Never alters the
        # 4-turn debate sequence; a failure here cannot break the debate.
        if (
            DEBATE_HANDOFF_ENABLED
            and isinstance(turn_result, dict)
            and turn_result.get("research_request")
        ):
            await _handle_debate_handoff(
                turn_result["research_request"],
                speaker,
                round_num,
                research_results,
                brief,
                stream,
            )

        # Small delay for pacing on camera
        await asyncio.sleep(0.3)

    return debate_transcript


async def run_moderator(
    debate_transcript: List[Dict[str, Any]],
    stream: EventStream,
    brief: Dict[str, Any] | None = None,
    research_results: Dict[str, Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """Run the moderator agent to synthesize the debate into a structured
    verdict. Falls back to a deterministic verdict on LLM failure so the
    pipeline always produces a plan.
    """
    from .agents.moderator import Moderator

    await stream.emit("moderator", "Moderator", "started", {
        "message": "Synthesizing verdict from debate",
    })

    moderator = Moderator()
    verdict = await moderator.run(
        debate_transcript,
        brief=brief or {},
        research=research_results or {},
    )

    plan = verdict.get("plan", {}) or {}
    await stream.emit_moderator_done(
        verdict.get("recommendation", "pursue_with_conditions"),
        int(verdict.get("confidence", 0)),
        verdict.get("rationale", ""),
        plan,
    )
    return verdict


async def run_governance(
    brief: Dict[str, Any],
    moderator_verdict: Dict[str, Any],
    stream: EventStream,
    research_results: Dict[str, Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """Run governance: deterministic policy first, narration after.

    The decision is determined by code in `engine.policy.decide`. The
    Gatekeeper LLM only narrates. If review is required, a
    `human_review status:"waiting"` event is also emitted from here so the
    UI shows the pause as soon as the decision is known.
    """
    from .agents.gatekeeper import run_gatekeeper

    await stream.emit("governance", "Compliance Gatekeeper", "started", {
        "message": "Running policy checks",
    })

    result = await run_gatekeeper(brief, moderator_verdict, research_packet=research_results)

    await stream.emit_governance_done(
        result["decision"],
        result["reason"],
        result["checks"],
        result["requiresHumanReview"],
    )
    # Also emit a separate "narration" event so the UI can render the prose
    # alongside the structured check list without changing the contract.
    await stream.emit("governance", "Compliance Gatekeeper", "running", {
        "narration": result.get("narration", ""),
    })

    if result["requiresHumanReview"]:
        rationale = moderator_verdict.get("rationale", "")
        await stream.emit_human_review_waiting(
            rationale[:280] or "Campaign Council recommends pursuing with conditions."
        )

    return result


async def run_action(
    governance_result: Dict[str, Any],
    stream: EventStream,
    plan: Dict[str, Any] | None = None,
    brief: Dict[str, Any] | None = None,
    research_results: Dict[str, Dict[str, Any]] | None = None,
    company: str = "Northwind Coffee",
) -> List[Dict[str, Any]]:
    """Run the 4 action agents in parallel against their MCP servers.

    Only runs when governance produced `approved` or `needs_review` AND we
    are past the human-review pause (callers gate the latter). Each agent
    calls its dedicated MCP stdio server, returns a structured artifact,
    and we emit an `action started` / `action done` event per agent.

    Returns the list of agent results so the caller (or a future canned-mode
    replay) can inspect them.
    """
    decision = (governance_result or {}).get("decision")
    if decision not in ("approved", "needs_review"):
        return []

    plan = plan or {}
    brief = brief or {}

    # The Compliance Reviewer's findings feed the Comms Agent so the launch
    # brief carries a "Pre-flight legal review" section — closing the loop
    # between research and a downstream artifact, not just the veto check.
    compliance_findings = (
        (research_results or {}).get("Compliance Reviewer", {}) or {}
    ).get("findings", []) or []

    agents = [
        MetaAdsAgent(),
        WalmartConnectAgent(),
        TrackingAgent(),
        SlackAgent(),
        EmailAgent(),
    ]

    async def _run_one(agent, dispatch_delay: float) -> Dict[str, Any]:
        # Cooperative stagger so the trace paces well on camera. The agents
        # still run concurrently — total wall-clock is bounded by the slowest
        # MCP call plus (n-1)*dispatch_delay, not the sum.
        await asyncio.sleep(dispatch_delay)
        await stream.emit_action_started(agent.name, f"Executing {agent.name}")
        # Only the Email Agent needs the Compliance Reviewer's findings, for the
        # "Pre-flight legal review" section of the launch-brief email.
        if isinstance(agent, EmailAgent):
            result = await agent.run(
                plan=plan,
                brief=brief,
                company=company,
                compliance_findings=compliance_findings,
            )
        else:
            result = await agent.run(plan=plan, brief=brief)
        await stream.emit_action_done(
            agent.name,
            result.get("system", ""),
            result.get("title", ""),
            result.get("preview", ""),
            result.get("artifactId", ""),
        )
        return {agent.name: result}

    gathered = await asyncio.gather(*[
        _run_one(a, idx * 0.25) for idx, a in enumerate(agents)
    ])
    return [g for g in gathered]


if __name__ == "__main__":
    # Test stub
    print("Orchestrator module loaded")
