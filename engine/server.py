"""FastAPI server for Campaign Council Engine.

Endpoints:
- GET /health   -> {"status": "ok"}
- GET /events   -> SSE event stream (broadcasts all events; UI filters by runId)
- POST /run     -> Start a new run, returns runId
- POST /approve -> Approve or reject a pending human review
"""

import asyncio
import os
from typing import Any, Dict
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from engine.event_adapter import create_event_stream
from .orchestrator import (
    run_research,
    run_debate,
    run_moderator,
    run_governance,
    run_action,
)
from .canned_run import run_canned_campaign
from .memory import record_decision_to_memory


def _is_canned_mode() -> bool:
    """Return True when DEMO_MODE=canned in the environment.

    Read at request time, not import time, so toggling the env var
    between runs takes effect without restarting the server.
    """
    return (os.getenv("DEMO_MODE") or "").strip().lower() == "canned"

app = FastAPI(title="Campaign Council Engine")

# CORS for Vite dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# One shared event queue. Every emitted event lands here. Every connected
# /events listener reads from here. UI filters by runId in the payload.
# Trade-off: one client per run is the implicit assumption, which is fine for
# the hackathon (one demo, one viewer at a time).
# ---------------------------------------------------------------------------
event_queue: asyncio.Queue = asyncio.Queue()

# Per-run state for the human-review pause. Keyed by runId.
# Holds the approval asyncio.Event and a "reject" flag.
run_state: Dict[str, Dict[str, Any]] = {}


@app.get("/health")
async def health():
    """Health check endpoint. Also surfaces which run mode is active."""
    return {
        "status": "ok",
        "mode": "canned" if _is_canned_mode() else "real",
    }


@app.get("/events")
async def events_endpoint(request: Request):
    """SSE endpoint. Streams every event from every run.

    The UI connects once on page load and filters events by runId
    (which is in every event's envelope).
    """

    async def gen():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    # Wait for an event, but wake up periodically to check
                    # the disconnect status so dead clients don't hang forever.
                    message = await asyncio.wait_for(event_queue.get(), timeout=15.0)
                    yield message
                except asyncio.TimeoutError:
                    # Send an SSE comment as a keep-alive ping. Per the SSE
                    # spec, lines starting with ":" are ignored by clients
                    # but keep the connection alive through proxies.
                    yield ": keep-alive\n\n"
        except asyncio.CancelledError:
            # Client disconnected, exit cleanly
            return

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # disable buffering on nginx-style proxies
        },
    )


@app.post("/run")
async def run_endpoint(request: Request):
    """Start a new Campaign Council run.

    Body:
    {
        "company": "Northwind Coffee",
        "brief": {
            "product": "Cold brew concentrate, 12-pack",
            "objective": "Back-to-school launch",
            "totalBudget": 180000,
            "durationWeeks": 6,
            "proposedChannels": [...]
        }
    }
    """
    body = await request.json()
    company = body.get("company", "Unknown Company")
    brief = body.get("brief", {})

    run_id = str(uuid4())

    # Initialize per-run state. The orchestrator may set "approval"
    # later when it reaches a human-review pause.
    run_state[run_id] = {"approval": None, "reject": False}

    # Canned-mode branch: emit a recorded event sequence with realistic
    # pacing, no external calls. The UI cannot tell the difference — same
    # envelope, same /approve gate.
    if _is_canned_mode():
        async def run_canned():
            stream = create_event_stream(run_id)
            stream.queue = event_queue

            approval_event = asyncio.Event()
            run_state[run_id]["approval"] = approval_event

            try:
                await run_canned_campaign(
                    company=company,
                    brief=brief,
                    stream=stream,
                    approval_event=approval_event,
                    is_rejected=lambda: bool(run_state.get(run_id, {}).get("reject")),
                )
            except Exception as e:  # noqa: BLE001
                try:
                    await stream.emit_system_done(
                        f"Canned run failed: {e}"
                    )
                except Exception:
                    pass
            finally:
                run_state.pop(run_id, None)

        asyncio.create_task(run_canned())
        return {"runId": run_id, "started": True, "mode": "canned"}

    async def run_campaign():
        stream = create_event_stream(run_id)
        stream.queue = event_queue  # all emits go to the shared queue

        try:
            await stream.emit(
                "system",
                "System",
                "started",
                {"message": f"Starting Campaign Council for {company}"},
            )

            # Research phase
            research_results = await run_research(brief, stream)

            # Debate phase — gets brief + research packet for grounded turns
            debate_results = await run_debate(research_results, stream, brief=brief)

            # Moderator phase — synthesizes debate into a structured verdict
            moderator_verdict = await run_moderator(
                debate_results, stream, brief=brief, research_results=research_results
            )

            # Governance phase — deterministic policy + LLM narration.
            # `run_governance` itself emits human_review:waiting when needed,
            # so the server does NOT re-emit it below.
            governance_result = await run_governance(
                brief, moderator_verdict, stream, research_results=research_results
            )

            decision = governance_result.get("decision")

            if decision == "vetoed":
                await stream.emit_system_done("Campaign council run completed - vetoed")
                return

            if decision == "needs_review":
                # Set up the approval event so /approve can release us
                approval_event = asyncio.Event()
                run_state[run_id]["approval"] = approval_event

                try:
                    await asyncio.wait_for(approval_event.wait(), timeout=300.0)
                except asyncio.TimeoutError:
                    run_state[run_id]["reject"] = True

                reason = run_state[run_id].get("human_reason", "")
                compliance_findings = (
                    (research_results or {}).get("Compliance Reviewer", {}) or {}
                ).get("findings", []) or []

                if run_state[run_id].get("reject"):
                    await stream.emit_human_review_done(
                        "rejected",
                        "Campaign rejected by user"
                        + (f": {reason}" if reason else " (no reason given)"),
                        reason=reason,
                    )
                    # Institutional audit memory (degrades gracefully).
                    await record_decision_to_memory(
                        run_id=run_id,
                        company=company,
                        brief=brief,
                        moderator_verdict=moderator_verdict,
                        human_decision="reject",
                        human_reason=reason,
                        compliance_findings=compliance_findings,
                    )
                    await stream.emit_system_done(
                        "Campaign council run completed - rejected"
                    )
                    return
                else:
                    await stream.emit_human_review_done(
                        "approved",
                        "Campaign approved by user"
                        + (f": {reason}" if reason else ""),
                        reason=reason,
                    )
                    # Institutional audit memory (degrades gracefully).
                    await record_decision_to_memory(
                        run_id=run_id,
                        company=company,
                        brief=brief,
                        moderator_verdict=moderator_verdict,
                        human_decision="approve",
                        human_reason=reason,
                        compliance_findings=compliance_findings,
                    )
                    await run_action(
                        governance_result,
                        stream,
                        plan=moderator_verdict.get("plan", {}),
                        brief=brief,
                        research_results=research_results,
                        company=company,
                    )

            elif decision == "approved":
                # Below the human-review threshold, fire actions directly
                await run_action(
                    governance_result,
                    stream,
                    plan=moderator_verdict.get("plan", {}),
                    brief=brief,
                    research_results=research_results,
                    company=company,
                )

            await stream.emit_system_done("Campaign council run completed successfully")

        except Exception as e:
            try:
                await stream.emit_system_done(
                    f"Campaign council run failed: {str(e)}"
                )
            except Exception:
                pass
        finally:
            run_state.pop(run_id, None)

    # Fire and forget; the orchestrator emits everything via the shared queue
    asyncio.create_task(run_campaign())

    return {"runId": run_id, "started": True}


@app.post("/approve")
async def approve_endpoint(request: Request):
    """Approve or reject a pending human review.

    Body:
    {
        "runId": "uuid",
        "decision": "approve" | "reject",
        "reason": "string (optional; used only on reject, surfaced in the
                   audit trail and memory)"
    }
    """
    body = await request.json()
    run_id = body.get("runId")
    decision = body.get("decision", "approve")
    reason = body.get("reason") or ""

    if not run_id or run_id not in run_state:
        return {"ok": False, "error": "No active run found"}

    state = run_state[run_id]
    approval_event = state.get("approval")

    if approval_event is None:
        return {"ok": False, "error": "Run is not awaiting human review"}

    # Store the reason on the state so downstream code (the human_review event
    # and the Phase 3 memory write) can use it.
    state["human_reason"] = reason
    if decision == "reject":
        state["reject"] = True

    if not approval_event.is_set():
        approval_event.set()

    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)