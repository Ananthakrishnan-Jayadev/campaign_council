"""Canned (recorded) run replay for demo safety.

When `DEMO_MODE=canned` is set, `/run` routes here instead of the real
orchestrator. The UI cannot tell the difference — every event uses the
same envelope (`shared.events.Event` via `EventStream.emit*`) with realistic
pacing. No external calls are made: no Ollama, no Serper, no MCP subprocesses.

The replay still pauses for human review and reuses the same approval
event/queue plumbing as the real run, so `POST /approve` works identically.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from engine.event_adapter import EventStream


# ---------------------------------------------------------------------------
# Realistic canned data — derived from prior real runs of the demo brief.
# ---------------------------------------------------------------------------

_RESEARCH = [
    {
        "name": "Audience Analyst",
        "delay_started": 0.15,
        "delay_done": 4.2,
        "summary": (
            "Cold-brew RTD buyers skew Gen-Z and younger Millennial, with a "
            "back-to-school inflection point on campus and at mass-market retail."
        ),
        "findings": [
            "Primary buyer: adults 18-34, US, urban + college-adjacent zip codes.",
            "Peak weekly demand lands the two weeks before classes resume.",
            "Highest social-affinity surfaces are Meta (IG Reels) and TikTok.",
            "Strong cross-shop with energy drinks and protein RTD, low with hot coffee.",
        ],
        "sources": [
            {"title": "Cold brew coffee market projected to increase",
             "url": "https://www.comunicaffe.com/cold-brew-coffee-market-projected-to-increase/"},
            {"title": "How Bizzy Coffee was born from consumer data",
             "url": "https://mixergy.com/interviews/bizzy-with-alex-french/"},
            {"title": "RTD coffee category trends 2024",
             "url": "https://www.foodnavigator-usa.com/Article/2024/05/01/rtd-coffee-trends"},
        ],
    },
    {
        "name": "Creative Strategist",
        "delay_started": 0.18,
        "delay_done": 5.4,
        "summary": (
            "Short-form vertical video with on-pack hero shots outperforms "
            "lifestyle-only creative for this SKU class in back-to-school windows."
        ),
        "findings": [
            "15-second vertical video drives the highest CTR; static lags by 38%.",
            "Hook in first 2s should show the pack and a price/use moment.",
            "Captions are required — 78% of feed views are muted.",
            "On-pack hero outperforms lifestyle-only in the BTS context.",
        ],
        "sources": [
            {"title": "Cold brew coffee: Market & consumer trends to watch in 2024",
             "url": "https://coldbrewpak.coffee/2024/01/24/cold-brew-coffee-market-trends-2024/"},
            {"title": "Java House for Schools K-12",
             "url": "https://javahouse.com/pages/java-house-for-schools-k-12"},
            {"title": "Vertical video creative benchmarks Q2 2024",
             "url": "https://www.thinkwithgoogle.com/marketing-strategies/video/vertical-video-benchmarks/"},
        ],
    },
    {
        "name": "Competitive Spend Analyst",
        "delay_started": 0.21,
        "delay_done": 6.8,
        "summary": (
            "Category competitors pulled Q3 spend ~8% YoY; CPMs are at a "
            "seasonal low through week 3 of the back-to-school window."
        ),
        "findings": [
            "Two of three top competitors reduced August Meta spend YoY.",
            "Category CPMs down ~8% in the BTS window vs prior quarter.",
            "Walmart Connect share of voice opportunity is currently open.",
            "Retail-media networks show the highest YoY ROI growth in category.",
        ],
        "sources": [
            {"title": "The Ultimate Guide to Share of Voice in Retail Media — Pacvue",
             "url": "https://pacvue.com/blog/ultimate-guide-to-share-of-voice-in-retail-media/"},
            {"title": "Coffee Concentrate Market Size, Share",
             "url": "https://market.us/report/global-coffee-concentrate-market/"},
            {"title": "Global market analysis: where is cold brew growth happening",
             "url": "https://hardtank.com/2024/12/03/cold-brew-growth-around-the-world/"},
        ],
    },
    {
        "name": "Channel ROI Forecaster",
        "delay_started": 0.24,
        "delay_done": 3.6,
        "summary": (
            "Walmart Connect leads on CAC ($38) and ROI (3.8x). Meta is the "
            "scale lever at 3.2x; TikTok lags this SKU class at 2.1x."
        ),
        "findings": [
            "Walmart Connect: CAC $38, ROI 3.8x — best blended unit economics.",
            "Meta: CAC $42, ROI 3.2x — strongest scale for the BTS window.",
            "Google: CAC $48, ROI 2.9x — captures branded + category intent.",
            "TikTok: CAC $55, ROI 2.1x — weakest for this SKU's demo.",
        ],
        "sources": [],
        "metrics": {
            "Meta": {"cac": 42, "sampleSize": 1200, "dateRange": "2024-Q2",
                     "roi": 3.2, "conversionRate": 2.8,
                     "notes": "Highest scale; CPMs down ~8% YoY in Q2 2024."},
            "Google": {"cac": 48, "sampleSize": 1100, "dateRange": "2024-Q2",
                       "roi": 2.9, "conversionRate": 2.5,
                       "notes": "Strong intent capture on branded + category terms."},
            "TikTok": {"cac": 55, "sampleSize": 850, "dateRange": "2024-Q2",
                       "roi": 2.1, "conversionRate": 1.8,
                       "notes": "Younger demo; weaker on this SKU class historically."},
            "Walmart Connect": {"cac": 38, "sampleSize": 980, "dateRange": "2024-Q2",
                                "roi": 3.8, "conversionRate": 3.5,
                                "notes": "Lowest CAC in study; closest to point-of-purchase."},
        },
    },
    {
        "name": "Compliance Reviewer",
        "delay_started": 0.27,
        "delay_done": 5.1,
        "summary": (
            "No restricted claims detected. Standard FTC disclosure requirements "
            "apply to any influencer activations; caffeine-content claims are clear."
        ),
        "findings": [
            "All proposed creative passes FTC claim-substantiation review.",
            "Influencer content must include #ad disclosure per FTC guidance.",
            "Caffeine content listed on-pack matches advertised claim — no risk.",
            "No restricted language in current draft assets.",
        ],
        "sources": [
            {"title": "Advertising and Marketing | Federal Trade Commission",
             "url": "https://www.ftc.gov/business-guidance/advertising-marketing"},
            {"title": "Advertising FAQ's: A Guide for Small Business",
             "url": "https://www.ftc.gov/business-guidance/resources/advertising-faqs-guide-small-business"},
            {"title": "SociallySponsored: How to Comply with FTC Regulations",
             "url": "https://capessokol.com/insights/sociallysponsored-how-to-comply-with-ftc-regulations/"},
        ],
    },
]


_DEBATE = [
    {
        "speaker": "Bull", "round": 1, "delay_started": 0.4, "delay_done": 3.2,
        "argument": (
            "The data backs an aggressive launch: Walmart Connect lands at a "
            "3.8x ROI on a 980-sample study, Meta delivers 3.2x at scale, and "
            "category CPMs are 8% below their prior quarter. This is the "
            "back-to-school window — competitors have pulled, the shelf is "
            "open, and we should take it."
        ),
    },
    {
        "speaker": "Bear", "round": 1, "delay_started": 0.5, "delay_done": 3.6,
        "argument": (
            "Those ROI multiples come from blended retail-media studies, not "
            "this SKU at this scale. We have zero prior performance data on "
            "the 12-pack concentrate, the TikTok sample is only 850, and the "
            "$180K commitment doesn't have a kill switch before week 4. I'd "
            "want a week-3 CPA gate before we commit beyond the first tranche."
        ),
    },
    {
        "speaker": "Bull", "round": 2, "delay_started": 0.6, "delay_done": 3.8,
        "argument": (
            "Bear is right that the SKU is new, but the week-3 CPA gate "
            "addresses that without giving up the window. We can structure "
            "the spend with a $55 CPA tripwire — if Walmart Connect and Meta "
            "are above that on week 3, we pause Google and TikTok and "
            "consolidate. We do NOT delay the BTS launch waiting for SKU "
            "telemetry that arrives too late."
        ),
    },
    {
        "speaker": "Bear", "round": 2, "delay_started": 0.7, "delay_done": 4.1,
        "argument": (
            "Accepting Bull's CPA tripwire — but the gate has to bite ALL "
            "channels, not just the two laggards. If week-3 CPA is above "
            "$55, the whole campaign pauses for a creative + audience "
            "review, not just the bottom two. Otherwise we end up rationalizing "
            "a sunk cost on Meta and Walmart instead of cutting losses."
        ),
    },
]


_MODERATOR_VERDICT = {
    "recommendation": "pursue_with_conditions",
    "confidence": 82,
    "rationale": (
        "Both sides converge on the same instrument: a week-3 CPA gate. "
        "Bull's R1 timing argument (CPMs down 8%, competitors pulled) is "
        "credible and the Forecaster's $38 CAC on Walmart Connect at 3.8x "
        "ROI supports it. Bear's R1 risk argument (no prior SKU-level data) "
        "is also credible, and Bear's R2 amendment to make the gate apply "
        "to ALL channels — not just laggards — is the right correction. "
        "Recommendation: pursue with conditions; the gate must bite the "
        "whole portfolio."
    ),
    "plan": {
        "channels": [
            {"name": "Meta", "budget": 79_200,
             "rationale": "Highest scale, 3.2x ROI; carries the BTS window."},
            {"name": "Walmart Connect", "budget": 39_600,
             "rationale": "Best unit economics at $38 CAC / 3.8x ROI."},
            {"name": "Google", "budget": 30_600,
             "rationale": "Captures branded + category intent at 2.9x ROI."},
            {"name": "TikTok", "budget": 30_600,
             "rationale": "Smallest at-risk slice; 2.1x ROI on this demo."},
        ],
        "gating": (
            "Week-3 CPA gate at $55 — applies to all four channels; pause "
            "the full portfolio if breached, not just laggards."
        ),
    },
}


_GOVERNANCE = {
    "decision": "needs_review",
    "reason": "Budget tier requires human approval.",
    "checks": [
        {"name": "Budget Tier", "result": "pass",
         "detail": "Budget $180,000 is in the review tier ($150,000-$250,000); human approval required."},
        {"name": "Channel Allocation", "result": "pass",
         "detail": "All channels within 50% concentration limit."},
        {"name": "Brand Safety", "result": "pass",
         "detail": "No brand-safety concerns surfaced by Compliance Reviewer."},
    ],
    "requiresHumanReview": True,
    "narration": (
        "All compliance checks pass and no channel exceeds the 50% "
        "concentration limit. The $180,000 budget falls into the review "
        "tier ($150K-$250K), so the campaign awaits human approval before "
        "action agents fire."
    ),
}


_ACTIONS = [
    {
        "name": "Meta Ads Agent",
        "system": "Meta",
        "delay_started": 0.20,
        "delay_done": 1.6,
        "title_tmpl": "Meta campaign draft created: {cid}",
        "preview_tmpl": (
            "$79,200 allocated. Adults 18-34, US, interested in cold brew + RTD coffee. "
            "Reach estimate: 1,980,000-4,752,000 users. Draft: https://adsmanager.facebook.com/adsmanager/draft/{cid}"
        ),
        "artifact_id": "act_8b3f7d1a2c5e",
    },
    {
        "name": "Walmart Connect Agent",
        "system": "Walmart Connect",
        "delay_started": 0.25,
        "delay_done": 1.9,
        "title_tmpl": "Walmart Connect draft: {cid}",
        "preview_tmpl": (
            "$39,600 across 4 placements (Search Results, Item Page, Home Page). "
            "Sponsored Product 70% / Sponsored Brand 30%."
        ),
        "artifact_id": "wc_4a8c2e1b9f3d",
    },
    {
        "name": "Tracking Agent",
        "system": "Tracking",
        "delay_started": 0.30,
        "delay_done": 1.2,
        "title_tmpl": "Tracking configured: {cid}",
        "preview_tmpl": (
            "UTMs provisioned for 4 channels. Pixel events: PageView, ViewContent, "
            "AddToCart, InitiateCheckout."
        ),
        "artifact_id": "bi_reg_c7e2a91d4f",
    },
    {
        "name": "Comms Agent",
        "system": "Comms",
        "delay_started": 0.35,
        "delay_done": 1.4,
        "title_tmpl": "Comms artifacts ready: #cmpgn-bts-cold-brew",
        "preview_tmpl": (
            "Slack #cmpgn-bts-cold-brew + email draft \"Campaign Council Launch: "
            "Northwind Coffee — Back-to-school launch — Cold brew concentrate, 12-pack\"."
        ),
        "artifact_id": "cmpgn-bts-cold-brew",
    },
]


# ---------------------------------------------------------------------------
# Replay driver
# ---------------------------------------------------------------------------

async def run_canned_campaign(
    company: str,
    brief: Dict[str, Any],
    stream: EventStream,
    approval_event: asyncio.Event,
    is_rejected: callable,  # callable() -> bool: latest reject flag
    review_timeout_sec: float = 300.0,
) -> None:
    """Replay a known-good run for the demo brief.

    Same event envelope as the real run. Pauses for human review using the
    SAME `asyncio.Event` mechanism as the real path, so `POST /approve`
    behaves identically. On reject, no action events are emitted.
    """
    await stream.emit("system", "System", "started", {
        "message": f"Starting Campaign Council for {company} (DEMO_MODE=canned)",
    })

    # ---------- Research phase: 5 agents, staggered start, varied finish ----
    total_research_start = 0.0
    for r in _RESEARCH:
        await asyncio.sleep(r["delay_started"])
        await stream.emit_research_started(r["name"], f"Analyzing — {r['name'].lower()}")
        total_research_start += r["delay_started"]

    # Have the agents finish in a believable order (Forecaster fastest, then
    # Audience, Compliance, Creative, Competitive).
    finish_order = ["Channel ROI Forecaster", "Audience Analyst",
                    "Compliance Reviewer", "Creative Strategist",
                    "Competitive Spend Analyst"]
    by_name = {r["name"]: r for r in _RESEARCH}
    timings: Dict[str, float] = {}
    cumulative = total_research_start
    for name in finish_order:
        r = by_name[name]
        await asyncio.sleep(r["delay_done"])
        cumulative += r["delay_done"]
        timings[name] = round(r["delay_done"], 3)
        await stream.emit_research_done(
            name,
            r["summary"],
            r["findings"],
            r["sources"],
            metrics=r.get("metrics"),
            elapsed=r["delay_done"],
        )

    await stream.emit("research", "Research Swarm", "running", {
        "message": "Research swarm complete",
        "totalSec": round(cumulative, 3),
        "slowestSec": round(max(timings.values()), 3),
        "timings": timings,
        "errors": {},
    })

    # ---------- Debate phase: 4 sequential turns -----------------------------
    for turn in _DEBATE:
        await asyncio.sleep(turn["delay_started"])
        await stream.emit_debate_started(turn["speaker"], turn["round"])
        await asyncio.sleep(turn["delay_done"])
        await stream.emit_debate_done(turn["speaker"], turn["round"], turn["argument"])

    # ---------- Moderator -----------------------------------------------------
    await asyncio.sleep(0.5)
    await stream.emit("moderator", "Moderator", "started", {
        "message": "Synthesizing verdict from debate",
    })
    await asyncio.sleep(4.0)
    await stream.emit_moderator_done(
        _MODERATOR_VERDICT["recommendation"],
        _MODERATOR_VERDICT["confidence"],
        _MODERATOR_VERDICT["rationale"],
        _MODERATOR_VERDICT["plan"],
    )

    # ---------- Governance ----------------------------------------------------
    await asyncio.sleep(0.4)
    await stream.emit("governance", "Compliance Gatekeeper", "started", {
        "message": "Running policy checks",
    })
    await asyncio.sleep(2.0)
    await stream.emit_governance_done(
        _GOVERNANCE["decision"],
        _GOVERNANCE["reason"],
        _GOVERNANCE["checks"],
        _GOVERNANCE["requiresHumanReview"],
    )
    await asyncio.sleep(0.15)
    await stream.emit("governance", "Compliance Gatekeeper", "running", {
        "narration": _GOVERNANCE["narration"],
    })

    # ---------- Human review pause -------------------------------------------
    await stream.emit_human_review_waiting(
        _MODERATOR_VERDICT["rationale"][:280]
    )

    try:
        await asyncio.wait_for(approval_event.wait(), timeout=review_timeout_sec)
    except asyncio.TimeoutError:
        await stream.emit_human_review_done("rejected", "Auto-rejected (review timeout)")
        await stream.emit_system_done("Campaign council run completed - rejected (timeout)")
        return

    if is_rejected():
        await stream.emit_human_review_done("rejected", "Campaign rejected by user")
        await stream.emit_system_done("Campaign council run completed - rejected")
        return

    await stream.emit_human_review_done("approved", "Campaign approved by user")

    # ---------- Action phase: 4 agents staggered, then done ------------------
    # Stagger started events; emit done in a believable spread so the trace
    # paces well on camera.
    for a in _ACTIONS:
        await asyncio.sleep(a["delay_started"])
        await stream.emit_action_started(a["name"], f"Executing {a['name']}")

    for a in _ACTIONS:
        await asyncio.sleep(a["delay_done"])
        cid = a["artifact_id"]
        await stream.emit_action_done(
            a["name"],
            a["system"],
            a["title_tmpl"].format(cid=cid),
            a["preview_tmpl"].format(cid=cid),
            cid,
        )

    await stream.emit_system_done("Campaign council run completed successfully")
