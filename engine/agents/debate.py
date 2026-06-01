"""Debate agents for the Campaign Council.

Two `BaseAgent`s — Bull and Bear — argue from opposite positions over the
research packet. Each call to `.run(context)` produces a single
`DebateArgument(argument)`; the orchestrator wraps that in a `DebateTurn`
that also carries `speaker` and `round`.

Prompt contract:
- argue ONLY from what the research packet actually says
- round 2 MUST quote or paraphrase the opponent's prior argument before
  countering
- 2-4 sentences, stay in role, do not concede
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from engine.config import model_for
from engine.agents.swarm import BaseAgent


# ---------------------------------------------------------------------------
# Output schemas
# ---------------------------------------------------------------------------

class ResearchHandoff(BaseModel):
    """Optional debate-time delegation back to a research agent.

    Fields default to empty strings so a partial/loose request from the LLM
    still validates (and never collapses the debater's turn into a fallback).
    The orchestrator ignores a request whose `target_agent` is empty/unknown.
    Only populated when DEBATE_HANDOFF_ENABLED is set.
    """
    target_agent: str = ""   # one of engine.agents.research.RESEARCH_AGENT_NAMES
    gap: str = ""            # what is missing from the research packet
    query: str = ""          # the search/query to run to fill the gap


class DebateArgument(BaseModel):
    """What the LLM produces per turn. The orchestrator adds speaker/round.

    `research_request` stays None on the default path (the handoff prompt is
    only shown when the feature flag is on), so existing behavior is unchanged.
    """
    argument: str
    research_request: Optional[ResearchHandoff] = None


class DebateTurn(BaseModel):
    """Full debate turn shape stored in the transcript."""
    speaker: str  # "Bull" | "Bear"
    round: int    # 1 | 2
    argument: str


# ---------------------------------------------------------------------------
# Prompt building
# ---------------------------------------------------------------------------

_JSON_RULE = (
    'Respond with ONLY a JSON object: {"argument": "..."}. '
    "No prose outside the JSON. No code fences."
)


def _compact_research(packet: Dict[str, Any]) -> str:
    """Compact the research packet for use inside a debate prompt."""
    lines: List[str] = []
    for name, result in (packet or {}).items():
        if not isinstance(result, dict):
            continue
        summary = result.get("summary", "")
        findings = result.get("findings", []) or []
        lines.append(f"### {name}")
        if summary:
            lines.append(f"Summary: {summary}")
        for f in findings[:4]:
            lines.append(f"- {f}")
        # Forecaster's CAC table is high-signal — surface it
        metrics = result.get("metrics")
        if isinstance(metrics, dict) and metrics:
            for ch, m in metrics.items():
                lines.append(
                    f"- {ch}: CAC=${m.get('cac')}, ROI={m.get('roi')}x, "
                    f"n={m.get('sampleSize')}"
                )
    return "\n".join(lines) or "(no research data)"


def _compact_transcript(transcript: List[Dict[str, Any]]) -> str:
    if not transcript:
        return "(no prior turns)"
    out = []
    for t in transcript:
        out.append(f"[{t.get('speaker')} R{t.get('round')}] {t.get('argument', '')}")
    return "\n".join(out)


def _handoff_prompt_parts() -> tuple[str, str]:
    """Return (handoff_block, json_rule) for the prompt.

    When the optional debate-handoff feature is OFF this returns an empty block
    and the original _JSON_RULE — so the default prompt is byte-for-byte
    unchanged. When ON, it appends instructions letting the debater delegate to
    a named research agent and switches to a JSON rule that documents the
    optional `research_request` object.
    """
    try:
        from engine.config import DEBATE_HANDOFF_ENABLED
    except Exception:  # noqa: BLE001 — config import must never break the prompt
        DEBATE_HANDOFF_ENABLED = False

    if not DEBATE_HANDOFF_ENABLED:
        return "", _JSON_RULE

    from engine.agents.research import RESEARCH_AGENT_NAMES

    names = ", ".join(f'"{n}"' for n in RESEARCH_AGENT_NAMES)
    block = (
        "OPTIONAL — REQUEST MISSING RESEARCH (handoff):\n"
        "If, and ONLY if, you identify a SPECIFIC factual gap a researcher "
        "could fill (e.g. missing SKU-level data, competitor CPM, a demographic "
        "detail), you may delegate by including a \"research_request\". Only do "
        "this when it would materially strengthen your case; otherwise set it "
        "to null. Always still produce your argument this turn.\n"
        f"Available researchers: [{names}].\n\n"
    )
    json_rule = (
        "Respond with ONLY a JSON object. Either:\n"
        '  {"argument": "...", "research_request": null}\n'
        "or, to request research:\n"
        '  {"argument": "...", "research_request": {"target_agent": '
        '"<one of the researchers above>", "gap": "<what is missing>", '
        '"query": "<search query to run>"}}\n'
        "No prose outside the JSON. No code fences."
    )
    return block, json_rule


def _build_user_prompt(role: str) -> Any:
    """Return a builder that produces the per-turn user prompt."""

    def builder(ctx: Dict[str, Any]) -> str:
        packet = ctx.get("research", {})
        transcript = ctx.get("transcript", []) or []
        round_num = ctx.get("round", 1)

        prior_opponent = ""
        if round_num == 2 and transcript:
            opponent = "Bear" if role == "Bull" else "Bull"
            for t in reversed(transcript):
                if t.get("speaker") == opponent:
                    prior_opponent = t.get("argument", "")
                    break

        round_rule = (
            "This is ROUND 1. State your strongest initial position grounded "
            "in the research above. 2-4 sentences."
            if round_num == 1
            else (
                "This is ROUND 2. You MUST begin by quoting or paraphrasing "
                "your opponent's prior argument (shown below), then counter "
                "it with a new angle from the research. Do NOT concede. "
                "2-4 sentences total.\n\n"
                f"OPPONENT'S PRIOR ARGUMENT TO COUNTER:\n\"{prior_opponent}\""
            )
        )

        handoff_block, json_rule = _handoff_prompt_parts()

        return (
            f"You are debating as the {role}. The opposing side is "
            f"{'Bear' if role == 'Bull' else 'Bull'}.\n\n"
            f"RESEARCH PACKET:\n{_compact_research(packet)}\n\n"
            f"DEBATE SO FAR:\n{_compact_transcript(transcript)}\n\n"
            f"{round_rule}\n\n"
            f"{handoff_block}"
            f"{json_rule}"
        )

    return builder


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

_BULL_SYSTEM = (
    "You are BULL — the optimistic, aggressive side of a retail-media "
    "Campaign Council debate. Your job is to argue FOR pursuing the campaign "
    "at full scale, citing specific upside signals from the research "
    "(competitor pullback, CPM dips, demo fit, ROI multiples, seasonal "
    "timing). Stay in role. Never concede. 2-4 sentences. Ground every "
    "claim in the research packet — do not invent numbers."
)

_BEAR_SYSTEM = (
    "You are BEAR — the cautious, risk-aware side of a retail-media "
    "Campaign Council debate. Your job is to argue AGAINST committing the "
    "full budget, citing specific risk signals from the research (sample "
    "size limits, channel concentration, missing SKU-level data, brand-"
    "safety flags). Stay in role. Never concede. 2-4 sentences. Ground "
    "every claim in the research packet — do not invent numbers."
)


def build_bull() -> BaseAgent:
    return BaseAgent(
        name="Bull",
        model=model_for("debate"),
        system_prompt=_BULL_SYSTEM,
        output_schema=DebateArgument,
        user_prompt_builder=_build_user_prompt("Bull"),
    )


def build_bear() -> BaseAgent:
    return BaseAgent(
        name="Bear",
        model=model_for("debate"),
        system_prompt=_BEAR_SYSTEM,
        output_schema=DebateArgument,
        user_prompt_builder=_build_user_prompt("Bear"),
    )


# ---------------------------------------------------------------------------
# Legacy class shims
# ---------------------------------------------------------------------------

class _DebateShim:
    _builder = staticmethod(lambda: None)  # type: ignore[assignment]
    _role = ""

    def __init__(self) -> None:
        self._agent: BaseAgent = self.__class__._builder()
        self.model = self._agent.model
        self.role = self.__class__._role

    async def run(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return await self._agent.run(context)


class Bull(_DebateShim):
    _builder = staticmethod(build_bull)
    _role = "Bull"


class Bear(_DebateShim):
    _builder = staticmethod(build_bear)
    _role = "Bear"
