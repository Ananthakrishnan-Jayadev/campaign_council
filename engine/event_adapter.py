"""Convert Continuum agent events to Campaign Council event envelope."""

import asyncio
from typing import Dict, Any, Optional
from datetime import datetime
from uuid import uuid4

from shared.events import Event, make_event


class EventStream:
    """Manages SSE event streaming for a single run."""

    def __init__(self, run_id: Optional[str] = None):
        self.run_id = run_id or str(uuid4())
        self.queue: asyncio.Queue = asyncio.Queue()

    async def emit(self, phase: str, agent_name: str, status: str, payload: Dict[str, Any]) -> None:
        """Emit an event to the stream."""
        event = make_event(phase, agent_name, status, payload, self.run_id)
        await self.queue.put(f"data: {event.model_dump_json()}\n\n")

    async def emit_started(self, agent_name: str, message: str = "") -> None:
        """Emit 'started' status for an agent."""
        await self.emit("system", agent_name, "started", {"message": message})

    async def emit_done(self, agent_name: str, payload: Dict[str, Any]) -> None:
        """Emit 'done' status for an agent."""
        await self.emit("system", agent_name, "done", payload)

    async def emit_research_started(self, agent_name: str, message: str = "") -> None:
        """Emit research phase started event."""
        await self.emit("research", agent_name, "started", {"message": message})

    async def emit_research_running(self, agent_name: str, message: str = "") -> None:
        """Emit research phase running event."""
        await self.emit("research", agent_name, "running", {"message": message})

    async def emit_research_done(
        self,
        agent_name: str,
        summary: str,
        findings: list,
        sources: list,
        metrics: Optional[Dict[str, Any]] = None,
        elapsed: Optional[float] = None,
        error: Optional[str] = None,
    ) -> None:
        """Emit research phase done event.

        `metrics` carries the Channel ROI Forecaster's CAC table; `error` is
        set when the agent fell back to a stub so the UI can render it as
        degraded but the run continues.
        """
        payload: Dict[str, Any] = {
            "summary": summary,
            "findings": findings,
            "sources": sources,
        }
        if metrics is not None:
            payload["metrics"] = metrics
        if elapsed is not None:
            payload["elapsedSec"] = round(elapsed, 3)
        if error:
            payload["error"] = error
        await self.emit("research", agent_name, "done", payload)

    async def emit_debate_started(self, agent_name: str, round_num: int) -> None:
        """Emit debate phase started event."""
        await self.emit("debate", agent_name, "started", {"speaker": agent_name, "round": round_num})

    async def emit_debate_done(self, agent_name: str, round_num: int, argument: str) -> None:
        """Emit debate phase done event."""
        await self.emit("debate", agent_name, "done", {"speaker": agent_name, "round": round_num, "argument": argument})

    async def emit_moderator_done(self, recommendation: str, confidence: int, rationale: str, plan: Dict) -> None:
        """Emit moderator phase done event."""
        await self.emit("moderator", "Moderator", "done", {
            "recommendation": recommendation,
            "confidence": confidence,
            "rationale": rationale,
            "plan": plan
        })

    async def emit_governance_done(self, decision: str, reason: str, checks: list, requires_review: bool) -> None:
        """Emit governance phase done event."""
        await self.emit("governance", "Compliance Gatekeeper", decision, {
            "decision": decision,
            "reason": reason,
            "checks": checks,
            "requiresHumanReview": requires_review
        })

    async def emit_human_review_waiting(self, recommendation_summary: str) -> None:
        """Emit human_review waiting event."""
        await self.emit("human_review", "System", "started", {
            "status": "waiting",
            "recommendationSummary": recommendation_summary
        })

    async def emit_human_review_done(
        self, status: str, recommendation_summary: str, reason: str = ""
    ) -> None:
        """Emit human_review done event.

        `reason` carries the human's optional free-text rationale (used mainly
        on reject). It is always present in the payload, possibly empty.
        """
        await self.emit("human_review", "System", "done", {
            "status": status,
            "reason": reason or "",
            "recommendationSummary": recommendation_summary,
        })

    async def emit_action_started(self, agent_name: str, message: str) -> None:
        """Emit action phase started event."""
        await self.emit("action", agent_name, "started", {"message": message})

    async def emit_action_done(self, agent_name: str, system: str, title: str, preview: str, artifact_id: str) -> None:
        """Emit action phase done event."""
        await self.emit("action", agent_name, "done", {
            "system": system,
            "title": title,
            "preview": preview,
            "artifactId": artifact_id
        })

    async def emit_system_done(self, message: str) -> None:
        """Emit system done event."""
        await self.emit("system", "System", "done", {"message": message})

    async def emit_system_started(self, message: str) -> None:
        """Emit system started event."""
        await self.emit("system", "System", "started", {"message": message})


def create_event_stream(run_id: Optional[str] = None) -> EventStream:
    """Factory function to create an EventStream instance."""
    return EventStream(run_id)


if __name__ == "__main__":
    # Test event generation
    import asyncio

    async def test():
        stream = create_event_stream("test-run-123")
        await stream.emit_research_started("Audience Analyst", "Analyzing audience data")
        await stream.emit_research_done("Audience Analyst", "Summary here", ["Finding 1"], [{"title": "Source", "url": "http://example.com"}])

    asyncio.run(test())
