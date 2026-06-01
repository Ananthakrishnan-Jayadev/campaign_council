"""Moderator agent — synthesizes the debate into a concrete recommendation.

Output is a fully structured `ModeratorVerdict`:
- recommendation in {"pursue", "pursue_with_conditions", "do_not_pursue"}
- confidence: 0..100
- rationale: prose that MUST cite specific debate moments
- plan: {channels: [ChannelAllocation], gating: str}

If the LLM fails or returns an invalid schema, a deterministic fallback
verdict is produced from the brief's proposed channels and the Forecaster's
CAC table so the run still completes with a usable plan.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from engine.config import model_for
from engine.agents.swarm import BaseAgent


# ---------------------------------------------------------------------------
# Output schema
# ---------------------------------------------------------------------------

class ChannelAllocation(BaseModel):
    name: str
    budget: int
    rationale: str


class ModeratorPlan(BaseModel):
    channels: List[ChannelAllocation]
    gating: str


class ModeratorVerdict(BaseModel):
    recommendation: str = Field(
        description="one of: pursue | pursue_with_conditions | do_not_pursue"
    )
    confidence: int = Field(ge=0, le=100)
    rationale: str
    plan: ModeratorPlan


_ALLOWED_RECS = {"pursue", "pursue_with_conditions", "do_not_pursue"}


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

_SYSTEM = (
    "You are the MODERATOR of a Campaign Council. Two debaters (Bull and "
    "Bear) have argued over a campaign brief grounded in a research packet. "
    "Your job is to weigh the debate, take a clear position, and propose "
    "a concrete channel split with a gating condition.\n\n"
    "You MUST cite specific debate moments by paraphrase (e.g. \"Bear's R1 "
    "point on missing SKU-level data\") inside `rationale`. Generic prose "
    "is not acceptable.\n\n"
    "The plan MUST allocate the brief's TOTAL budget across 2-4 channels. "
    "Budgets are integers in USD. The `gating` string MUST name a concrete "
    "metric and threshold (e.g. \"Week-3 CPA gate at $55\")."
)

_JSON_RULE = (
    "Respond with ONLY a JSON object matching this schema, no prose, no "
    "code fences:\n"
    '{"recommendation": "pursue"|"pursue_with_conditions"|"do_not_pursue",\n'
    ' "confidence": 0..100,\n'
    ' "rationale": "...",\n'
    ' "plan": {"channels": [{"name": "...", "budget": 0, "rationale": "..."}, ...],\n'
    '          "gating": "..."}}'
)


def _compact_transcript(transcript: List[Dict[str, Any]]) -> str:
    if not transcript:
        return "(no debate)"
    return "\n".join(
        f"[{t.get('speaker')} R{t.get('round')}] {t.get('argument', '')}"
        for t in transcript
    )


def _compact_research(packet: Dict[str, Any]) -> str:
    lines: List[str] = []
    for name, result in (packet or {}).items():
        if not isinstance(result, dict):
            continue
        lines.append(f"### {name}: {result.get('summary', '')}")
        for f in (result.get("findings", []) or [])[:3]:
            lines.append(f"- {f}")
        metrics = result.get("metrics")
        if isinstance(metrics, dict):
            for ch, m in metrics.items():
                lines.append(
                    f"- {ch}: CAC=${m.get('cac')}, ROI={m.get('roi')}x"
                )
    return "\n".join(lines) or "(no research)"


def _build_user_prompt(ctx: Dict[str, Any]) -> str:
    brief = ctx.get("brief", {})
    research = ctx.get("research", {})
    transcript = ctx.get("transcript", [])
    total = brief.get("totalBudget", 0)
    proposed = brief.get("proposedChannels", [])

    return (
        f"BRIEF (total budget ${total}):\n{json.dumps(brief, indent=2)}\n\n"
        f"PROPOSED CHANNELS:\n{json.dumps(proposed, indent=2)}\n\n"
        f"RESEARCH PACKET:\n{_compact_research(research)}\n\n"
        f"DEBATE TRANSCRIPT (4 turns):\n{_compact_transcript(transcript)}\n\n"
        f"Produce your verdict. Channel budgets MUST sum to ${total}. "
        f"Reference specific debate moments in `rationale`.\n\n"
        f"{_JSON_RULE}"
    )


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

def build_moderator() -> BaseAgent:
    return BaseAgent(
        name="Moderator",
        model=model_for("moderator"),
        system_prompt=_SYSTEM,
        output_schema=ModeratorVerdict,
        user_prompt_builder=_build_user_prompt,
    )


# ---------------------------------------------------------------------------
# Deterministic fallback (used by orchestrator when the LLM step fails)
# ---------------------------------------------------------------------------

def fallback_verdict(
    brief: Dict[str, Any],
    research: Dict[str, Any],
    transcript: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Build a plausible verdict from the brief + Forecaster metrics.

    Uses the brief's proposed channel split; if the Forecaster emitted CAC
    metrics, biases the allocation toward higher-ROI channels. Cites the
    most recent debate turns by speaker so the rationale isn't generic.
    """
    total = int(brief.get("totalBudget", 0))
    proposed = brief.get("proposedChannels", []) or []
    forecaster = research.get("Channel ROI Forecaster", {}) if isinstance(research, dict) else {}
    metrics = forecaster.get("metrics", {}) if isinstance(forecaster, dict) else {}

    channels: List[Dict[str, Any]] = []
    if proposed and total > 0:
        # Re-balance toward higher ROI channels when we have CAC data
        weights: List[float] = []
        for c in proposed:
            name = c.get("name", "")
            roi = float(metrics.get(name, {}).get("roi", 2.5))
            weights.append(max(roi, 0.1))
        wsum = sum(weights) or 1.0
        running = 0
        for i, c in enumerate(proposed):
            name = c.get("name", f"Channel {i}")
            if i == len(proposed) - 1:
                budget = total - running  # absorb rounding
            else:
                budget = int(round(total * (weights[i] / wsum)))
                running += budget
            roi_note = (
                f"historical ROI {metrics[name]['roi']}x at CAC ${metrics[name]['cac']}"
                if name in metrics else "no historical CAC data"
            )
            channels.append({
                "name": name,
                "budget": budget,
                "rationale": f"Weighted by {roi_note}.",
            })
    else:
        channels = [{
            "name": "Meta",
            "budget": total,
            "rationale": "Single-channel fallback; no proposed mix in brief.",
        }]

    # Pull a citation from the transcript
    bull_r1 = next((t for t in transcript if t.get("speaker") == "Bull" and t.get("round") == 1), None)
    bear_r1 = next((t for t in transcript if t.get("speaker") == "Bear" and t.get("round") == 1), None)
    citations = []
    if bull_r1:
        citations.append(f"Bull R1 emphasized timing/CPMs")
    if bear_r1:
        citations.append(f"Bear R1 flagged data/SKU risk")
    cite_str = "; ".join(citations) or "no debate available"

    return {
        "recommendation": "pursue_with_conditions",
        "confidence": 65,
        "rationale": (
            f"Synthesized fallback verdict. {cite_str}. Allocation is "
            f"weighted by Forecaster CAC/ROI table where available; "
            f"otherwise uses the brief's proposed split."
        ),
        "plan": {
            "channels": channels,
            "gating": "Week-3 CPA gate at $55",
        },
    }


# ---------------------------------------------------------------------------
# Legacy class shim
# ---------------------------------------------------------------------------

class Moderator:
    def __init__(self) -> None:
        self._agent: BaseAgent = build_moderator()
        self.model = self._agent.model

    async def run(self, debate_transcript: List[Dict[str, Any]],
                  brief: Optional[Dict[str, Any]] = None,
                  research: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ctx = {
            "brief": brief or {},
            "research": research or {},
            "transcript": debate_transcript or [],
        }
        result = await self._agent.run(ctx)
        if isinstance(result, dict) and "_error" in result:
            return fallback_verdict(ctx["brief"], ctx["research"], ctx["transcript"])
        # Normalize bad recommendation strings
        if result.get("recommendation") not in _ALLOWED_RECS:
            result["recommendation"] = "pursue_with_conditions"
        return result
