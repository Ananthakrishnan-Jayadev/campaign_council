"""Fake event stream generator for UI development.

Serves the same SSE contract as the real Engine so the UI can be built
without any real agent execution.

Run:
    cd shared
    python fake_stream.py
or:
    uvicorn shared.fake_stream:app --port 8001 --reload  (from project root)
"""

import asyncio
import json
import os
import sys
from typing import Any, Dict
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

# Allow running directly: python shared/fake_stream.py
if __package__ in (None, ""):
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from shared.events import Event, make_event

app = FastAPI(title="Campaign Council Fake Stream")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# ONE shared event queue. All emitted events land here. All /events listeners
# read from here. UI filters by runId in the payload.
# ---------------------------------------------------------------------------
event_queue: asyncio.Queue = asyncio.Queue()

# Per-run approval events for the human-review pause
pending_approvals: Dict[str, asyncio.Event] = {}
rejected_runs: set = set()


# ============================================================================
# Fake data (unchanged)
# ============================================================================

COMPANY = "Northwind Coffee"

RESEARCH_FINDINGS = {
    "Audience Analyst": {
        "summary": "Gen Z and young Millennials are the core cold brew audience, with 68% purchasing weekly. Peak interest spikes 2 weeks before school starts.",
        "findings": [
            "68% of cold brew buyers are aged 18-34",
            "Peak purchase window: 2 weeks before school starts",
            "72% prefer single-serve formats for convenience",
            "Price sensitivity increases with budget constraints",
        ],
        "sources": [
            {"title": "2024 Cold Brew Consumer Trends Report", "url": "https://www.ncausa.org/News/2024-Cold-Brew-Consumer-Trends"},
            {"title": "Gen Z Beverage Consumption Survey", "url": "https://www.pewresearch.org/fact-tank/2024/05/15/gen-z-beverage-consumption/"},
        ],
    },
    "Creative Strategist": {
        "summary": "Back-to-school theme resonates strongly. Visual identity should emphasize refreshment and academic energy.",
        "findings": [
            "Back-to-school theme scores 8.2/10 in brand association tests",
            "Bright, energetic visuals outperform minimalist designs by 37%",
            "Student lifestyle imagery increases engagement by 41%",
        ],
        "sources": [
            {"title": "Seasonal Campaign Effectiveness Study", "url": "https://www.advertising-age.com/campaign-effectiveness-2024"},
            {"title": "Visual Identity Benchmark Report", "url": "https://www.creativereview.co.uk/seasonal-visual-trends-2024/"},
        ],
    },
    "Competitive Spend Analyst": {
        "summary": "Competitors are reducing Q3 spend; our 15% increase gives significant share gain opportunity.",
        "findings": [
            "Top 3 competitors reducing Q3 spend by 12% YoY",
            "Our 15% increase gives 22% share gain opportunity",
            "Digital CPMs down 8% in July (post-graduation dip)",
        ],
        "sources": [
            {"title": "Q3 Competitive Media Spend Report", "url": "https://www.iab.com/news/q3-competitive-spend-report/"},
            {"title": "Retail Media Network Benchmark", "url": "https://www.rmnassociation.org/benchmark-2024"},
        ],
    },
    "Channel ROI Forecaster": {
        "summary": "Meta and Walmart Connect show highest ROI for retail media. TikTok underperforms for this demographic.",
        "findings": [],
        "sources": [],
        "metrics": {
            "Meta": {"cac": 42, "sampleSize": 1200, "roi": 3.2},
            "Walmart Connect": {"cac": 38, "sampleSize": 980, "roi": 3.8},
            "TikTok": {"cac": 55, "sampleSize": 850, "roi": 2.1},
            "Google": {"cac": 48, "sampleSize": 1100, "roi": 2.9},
        },
    },
    "Compliance Reviewer": {
        "summary": "All proposed claims are compliant. Health claims require disclaimer: 'Results may vary'.",
        "findings": [
            "All proposed claims pass compliance review",
            "Health claims require disclaimer: 'Results may vary'",
            "No restricted language found in creative assets",
        ],
        "sources": [
            {"title": "FTC Endorsement Guidelines 2024", "url": "https://www.ftc.gov/tips-advice/business-center/guidance/ftcs-endorsement-guidelines-2024"},
        ],
    },
}

DEBATE_ARGUMENTS = {
    "Bull": {
        "round1": "The data is clear: Gen Z is our core audience, and they're returning to campus in 3 weeks. Competitors are pulling back, CPMs are down, and our creative tests show 41% higher engagement with back-to-school themes. This is our biggest opportunity in 18 months.",
        "round2": "The Bear's concerns about budget are valid, but they're missing the timing window. If we delay, we lose the pre-school-start spike. The Meta and Walmart data shows CAC under $45 with 3.2x+ ROI. This isn't just viable, it's urgent.",
    },
    "Bear": {
        "round1": "I respect the data, but we're committing $180K with no performance history for this product. The channel mix is heavy on Meta (44%) and Walmart (22%), but we have no prior campaign data for this specific SKU. I'd recommend testing with $50K first.",
        "round2": "The timing argument is strong, but so is the risk. If the first week underperforms, we've burned $79K on Meta alone with no course correction. I propose a week-3 performance gate: if CPA exceeds $55, we pause and re-evaluate before week 4.",
    },
}

MODERATOR_RECOMMENDATION = {
    "recommendation": "pursue_with_conditions",
    "confidence": 78,
    "rationale": "Bull makes a compelling timing argument. Bear's risk concerns are equally valid. The compromise is pursue_with_conditions: implement the full plan but add the week-3 CPA gate at $55.",
}

HUMAN_REVIEW_SUMMARY = (
    "Campaign Council recommends pursuing the Northwind Cold Brew back-to-school campaign "
    "with a $180K budget across Meta (44%), Walmart Connect (22%), Google (17%), and TikTok (17%). "
    "Conditions: week-3 CPA gate at $55. Confidence: 78%."
)

ACTION_ARTIFACTS = {
    "Meta": {"title": "Campaign draft created", "preview": '{"name": "Northwind_ColdBrew_BTS_2024", "status": "draft", "budget": 79200}', "artifactId": "act_1a2b3c4d5e6f"},
    "Walmart Connect": {"title": "Campaign created", "preview": '{"campaignName": "NW_ColdBrew_BTS2024", "budget": 39600}', "artifactId": "wc_9f8e7d6c5b4a"},
    "Tracking": {"title": "Conversion tracking configured", "preview": '{"pixelId": "fb_1234567890", "events": ["Purchase","AddToCart"]}', "artifactId": "tk_5a4b3c2d1e0f"},
    "Comms": {"title": "Launch announcement drafted", "preview": '{"subject": "Introducing Northwind Cold Brew", "body": "Get ready for back-to-school..."}', "artifactId": "cm_7b6c5d4e3f2a"},
}


# ============================================================================
# Emit helper
# ============================================================================

async def emit(phase, agentName, status, payload, runId):
    event = make_event(
        phase=phase,
        agentName=agentName,
        status=status,
        payload=payload,
        runId=runId,
    )
    data = event.model_dump_json()
    await event_queue.put(f"data: {data}\n\n")


# ============================================================================
# The scripted run
# ============================================================================

async def stream_research_agent(agent: str, runId: str) -> None:
    findings = RESEARCH_FINDINGS[agent]
    await emit("research", agent, "started", {"message": f"Analyzing {agent}"}, runId)
    await asyncio.sleep(1.0 + (hash(agent) % 3))
    await emit("research", agent, "running", {"message": f"Compiling findings for {agent}"}, runId)
    await asyncio.sleep(1.0 + (hash(agent) % 2))
    payload = {
        "summary": findings["summary"],
        "findings": findings["findings"],
        "sources": findings["sources"],
    }
    if findings.get("metrics"):
        payload["metrics"] = findings["metrics"]
    await emit("research", agent, "done", payload, runId)


async def stream_action_agent(agent: str, runId: str) -> None:
    system = agent.split(" ")[0]
    if system == "Walmart":
        system = "Walmart Connect"
    msg_map = {
        "Meta Ads Agent": "Creating Meta campaign draft",
        "Walmart Connect Agent": "Setting up Walmart Connect campaign",
        "Tracking Agent": "Implementing conversion tracking pixels",
        "Comms Agent": "Drafting launch announcement",
    }
    await emit("action", agent, "started", {"message": msg_map[agent]}, runId)
    await asyncio.sleep(1.5 + (hash(agent) % 2))
    artifact = ACTION_ARTIFACTS[system]
    await emit("action", agent, "done", {
        "system": system,
        "title": artifact["title"],
        "preview": artifact["preview"],
        "artifactId": artifact["artifactId"],
    }, runId)


async def stream_full_run(runId: str, veto: bool = False) -> None:
    try:
        await emit("system", "System", "started",
                   {"message": f"Starting campaign council run for {COMPANY}", "company": COMPANY},
                   runId)
        await asyncio.sleep(0.5)

        # Research, 5 in parallel
        research_agents = list(RESEARCH_FINDINGS.keys())
        await asyncio.gather(*[stream_research_agent(a, runId) for a in research_agents])
        await asyncio.sleep(1.0)

        # Debate
        for rnd in (1, 2):
            for speaker in ("Bull", "Bear"):
                await emit("debate", speaker, "started",
                           {"speaker": speaker, "round": rnd, "argument": ""}, runId)
                await asyncio.sleep(0.4)
                await emit("debate", speaker, "done",
                           {"speaker": speaker, "round": rnd,
                            "argument": DEBATE_ARGUMENTS[speaker][f"round{rnd}"]}, runId)
                await asyncio.sleep(1.0)

        # Moderator
        await emit("moderator", "Moderator", "started",
                   {"message": "Synthesizing recommendation from debate"}, runId)
        await asyncio.sleep(2.0)
        mod = dict(MODERATOR_RECOMMENDATION)
        mod["plan"] = {
            "channels": [
                {"name": "Meta", "budget": 79200, "rationale": "Highest ROI at 3.2x"},
                {"name": "Walmart Connect", "budget": 39600, "rationale": "3.8x ROI"},
                {"name": "Google", "budget": 30600, "rationale": "Search intent capture"},
                {"name": "TikTok", "budget": 30600, "rationale": "Brand awareness"},
            ],
            "gating": "Week-3 CPA gate at $55",
        }
        await emit("moderator", "Moderator", "done", mod, runId)
        await asyncio.sleep(1.0)

        # Governance
        await emit("governance", "Compliance Gatekeeper", "started",
                   {"message": "Running policy checks"}, runId)
        await asyncio.sleep(2.0)

        if veto:
            await emit("governance", "Compliance Gatekeeper", "vetoed", {
                "decision": "vetoed",
                "reason": "Budget tier exceeds policy threshold",
                "checks": [
                    {"name": "Budget Tier", "result": "fail", "detail": "Exceeds $150K threshold"},
                    {"name": "Channel Allocation", "result": "pass", "detail": "Within policy"},
                    {"name": "Brand Safety", "result": "pass", "detail": "Compliant"},
                ],
                "requiresHumanReview": False,
            }, runId)
            await emit("system", "System", "done",
                       {"message": "Run completed - vetoed", "company": COMPANY}, runId)
            return

        # needs_review path
        await emit("governance", "Compliance Gatekeeper", "needs_review", {
            "decision": "needs_review",
            "reason": "Budget tier requires human approval ($180K exceeds $150K threshold)",
            "checks": [
                {"name": "Channel Allocation", "result": "pass", "detail": "Meta and Walmart are top performers"},
                {"name": "Brand Safety", "result": "pass", "detail": "All creative passes compliance"},
                {"name": "Budget Tier", "result": "fail", "detail": "$180K exceeds $150K threshold"},
            ],
            "requiresHumanReview": True,
        }, runId)

        # Human review pause
        await emit("human_review", "System", "started",
                   {"status": "waiting", "recommendationSummary": HUMAN_REVIEW_SUMMARY}, runId)

        approval_event = asyncio.Event()
        pending_approvals[runId] = approval_event
        try:
            await asyncio.wait_for(approval_event.wait(), timeout=300.0)
        except asyncio.TimeoutError:
            rejected_runs.add(runId)

        if runId in rejected_runs:
            await emit("human_review", "System", "done",
                       {"status": "rejected", "recommendationSummary": HUMAN_REVIEW_SUMMARY}, runId)
            await emit("system", "System", "done",
                       {"message": "Run completed - rejected", "company": COMPANY}, runId)
            rejected_runs.discard(runId)
            return

        await emit("human_review", "System", "done",
                   {"status": "approved", "recommendationSummary": HUMAN_REVIEW_SUMMARY}, runId)

        # Action, 4 in parallel
        action_agents = ["Meta Ads Agent", "Walmart Connect Agent", "Tracking Agent", "Comms Agent"]
        await asyncio.gather(*[stream_action_agent(a, runId) for a in action_agents])

        await emit("system", "System", "done",
                   {"message": "Campaign council run completed successfully", "company": COMPANY}, runId)
    finally:
        pending_approvals.pop(runId, None)


# ============================================================================
# Endpoints
# ============================================================================

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/events")
async def events_endpoint(request: Request):
    async def gen():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(event_queue.get(), timeout=15.0)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/run")
async def run_endpoint(request: Request):
    body = await request.json()
    veto = False
    if request.query_params.get("veto", "").lower() == "true":
        veto = True
    if isinstance(body, dict) and body.get("brief", {}).get("forceVeto") is True:
        veto = True

    runId = str(uuid4())
    asyncio.create_task(stream_full_run(runId, veto=veto))
    return {"runId": runId, "started": True}


@app.post("/approve")
async def approve_endpoint(request: Request):
    body = await request.json()
    runId = body.get("runId")
    decision = body.get("decision", "approve")

    if runId not in pending_approvals:
        return {"ok": False, "error": "No pending approval for this runId"}

    if decision == "reject":
        rejected_runs.add(runId)

    pending_approvals[runId].set()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("fake_stream:app", host="0.0.0.0", port=8001, reload=True)