"""Compliance Gatekeeper agent for the governance phase.

The Gatekeeper does NOT decide. Code decides. The agent only narrates the
deterministic policy result in human-readable prose so the UI has something
to display alongside the structured check list.

Flow:
    1. `evaluate_policy(brief, verdict, research)` -> list[PolicyCheck]
    2. `decide(checks, total_budget)` -> {decision, reason, requiresHumanReview}
    3. Gatekeeper `BaseAgent` narrates the result.

If narration fails (LLM down, schema bust, etc.) we fall back to a
deterministic narration template — the run still completes.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from engine.config import model_for
from engine.agents.swarm import BaseAgent
from engine.policy import evaluate_policy, decide


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class GatekeeperNarration(BaseModel):
    """What the LLM produces — prose only. Decision is set by code."""
    narration: str


class GatekeeperResult(BaseModel):
    decision: str  # "approved" | "needs_review" | "vetoed"
    reason: str
    checks: List[Dict[str, Any]]
    requiresHumanReview: bool
    narration: str


# ---------------------------------------------------------------------------
# Narration agent
# ---------------------------------------------------------------------------

_SYSTEM = (
    "You are the Compliance Gatekeeper. You DO NOT decide outcomes — the "
    "decision is given to you. Your job is to narrate the policy result in "
    "2-3 sentences for the campaign team. Be specific: name the failing "
    "check (if any), name the budget tier, and state what happens next "
    "(auto-approve, await human review, or veto). Plain language, no "
    "marketing fluff."
)

_JSON_RULE = (
    'Respond with ONLY: {"narration": "..."}. No prose outside. No code fences.'
)


def _build_user_prompt(ctx: Dict[str, Any]) -> str:
    decision = ctx.get("decision", "")
    reason = ctx.get("reason", "")
    checks = ctx.get("checks", [])
    return (
        f"DECISION (already determined by policy code, not by you): {decision}\n"
        f"REASON: {reason}\n\n"
        f"POLICY CHECKS:\n{json.dumps(checks, indent=2, default=str)}\n\n"
        f"Write a 2-3 sentence narration explaining this outcome. Reference "
        f"the specific check names above.\n\n"
        f"{_JSON_RULE}"
    )


def build_gatekeeper_narrator() -> BaseAgent:
    return BaseAgent(
        name="Compliance Gatekeeper",
        model=model_for("governance"),
        system_prompt=_SYSTEM,
        output_schema=GatekeeperNarration,
        user_prompt_builder=_build_user_prompt,
    )


def _deterministic_narration(decision: str, reason: str, checks: List[Dict[str, Any]]) -> str:
    """Fallback narration when the LLM step fails."""
    failed = [c for c in checks if c.get("result") == "fail"]
    if decision == "vetoed" and failed:
        names = ", ".join(c["name"] for c in failed)
        return (
            f"Campaign vetoed by policy: {names} failed. {reason} "
            f"No action agents will run."
        )
    if decision == "needs_review":
        return (
            f"All compliance checks pass, but the budget tier requires human "
            f"review before action. {reason}"
        )
    return f"All policy checks pass. {reason} Proceeding to action."


# ---------------------------------------------------------------------------
# Top-level entry used by the orchestrator
# ---------------------------------------------------------------------------

async def run_gatekeeper(
    brief: Dict[str, Any],
    moderator_verdict: Dict[str, Any],
    research_packet: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run policy + narration. Returns a fully populated GatekeeperResult dict.

    Decision is determined by code (`evaluate_policy` + `decide`). The
    Gatekeeper LLM only produces the prose narration.
    """
    checks = evaluate_policy(brief, moderator_verdict, research_packet=research_packet)
    decision_info = decide(checks, int(brief.get("totalBudget", 0)))
    checks_dump = [c.model_dump() for c in checks]

    narrator = build_gatekeeper_narrator()
    narration_result = await narrator.run({
        "decision": decision_info["decision"],
        "reason": decision_info["reason"],
        "checks": checks_dump,
    })

    if isinstance(narration_result, dict) and "_error" not in narration_result:
        narration = narration_result.get("narration") or _deterministic_narration(
            decision_info["decision"], decision_info["reason"], checks_dump
        )
    else:
        narration = _deterministic_narration(
            decision_info["decision"], decision_info["reason"], checks_dump
        )

    return {
        "decision": decision_info["decision"],
        "reason": decision_info["reason"],
        "checks": checks_dump,
        "requiresHumanReview": decision_info["requiresHumanReview"],
        "narration": narration,
    }


# ---------------------------------------------------------------------------
# Legacy class shim
# ---------------------------------------------------------------------------

class ComplianceGatekeeper:
    def __init__(self) -> None:
        self.model = model_for("governance")

    async def run(
        self,
        brief: Dict[str, Any],
        moderator_verdict: Dict[str, Any],
        research_packet: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return await run_gatekeeper(brief, moderator_verdict, research_packet)
