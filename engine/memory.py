"""Decision memory writes via Continuum's shared memory client.

Every human decision at the governance gate — APPROVE or REJECT — is recorded
as a natural-language statement that future agents can search semantically.
This is institutional audit memory: a record of how marketing decisions were
made and where humans overruled the AI's recommendation.

DEGRADES GRACEFULLY BY DESIGN. If memory is disabled, the Continuum memory
client is unavailable, or the write itself fails, this module logs a warning
and returns. A memory failure must NEVER break the campaign flow — the full
/run -> /approve -> action path works whether or not memory is reachable.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def memory_enabled() -> bool:
    """True only when MEMORY_ENABLED is explicitly turned on in the env.

    Read at call time (not import time) so toggling the flag between runs
    takes effect without restarting the server.
    """
    return (os.getenv("MEMORY_ENABLED") or "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def _get_memory_client():
    """Best-effort fetch of Continuum's shared memory client.

    Returns None on ANY failure (package missing, container missing, attribute
    missing). Never raises — the caller treats None as "memory unavailable".
    """
    try:
        from orchestrator.core.container import get_container  # local import
        return getattr(get_container(), "memory_client", None)
    except Exception as e:  # noqa: BLE001 — any failure -> degrade
        logger.info("[memory] Continuum memory client unavailable: %s", e)
        return None


async def record_decision_to_memory(
    run_id: str,
    company: str,
    brief: Dict[str, Any],
    moderator_verdict: Dict[str, Any],
    human_decision: str,
    human_reason: str,
    compliance_findings: Optional[List[str]] = None,
) -> None:
    """Write a natural-language summary of the human decision to shared memory.

    Called right after the human_review `done` event is emitted, for BOTH the
    approve and reject branches. Never raises; degrades to a single warning
    line on any failure.
    """
    compliance_findings = compliance_findings or []
    try:
        if not memory_enabled():
            logger.info(
                "[memory] MEMORY_ENABLED not set; skipping decision write for run %s",
                run_id,
            )
            return

        memory_client = _get_memory_client()
        if memory_client is None:
            logger.info(
                "[memory] Memory client unavailable; skipping decision write for run %s",
                run_id,
            )
            return

        brief = brief or {}
        moderator_verdict = moderator_verdict or {}

        product = brief.get("product", "unknown product")
        total_budget = brief.get("totalBudget", 0) or 0
        objective = brief.get("objective", "no objective stated")
        recommendation = moderator_verdict.get("recommendation", "unknown")
        confidence = moderator_verdict.get("confidence", 0)

        # Summarize the first few compliance flags (truncated) for context.
        flag_summary = ""
        if compliance_findings:
            flags = [str(f)[:100] for f in compliance_findings[:3]]
            flag_summary = " Compliance flags: " + "; ".join(flags) + "."

        try:
            budget_str = f"${int(total_budget):,}"
        except (TypeError, ValueError):
            budget_str = f"${total_budget}"

        verb = "APPROVED" if human_decision == "approve" else "REJECTED"
        statement = (
            f"A human {verb} a {budget_str} campaign for {company} "
            f"({product}) with objective '{objective}'. The Moderator had "
            f"recommended '{recommendation}' at {confidence}% confidence. "
            f"Human reason: '{human_reason or '(none given)'}'.{flag_summary}"
        )

        # Shared scope — institutional memory, not per-user. user_id is required
        # by the mem0 API but acts as a namespace here. Use a `user` role (mem0
        # extracts from user/assistant turns, not system) and store verbatim.
        add_kwargs = {
            "messages": [{"role": "user", "content": statement}],
            "user_id": "campaign-council",
            "metadata": {
                "run_id": run_id,
                "decision": human_decision,
                "company": company,
                "product": product,
                "total_budget": total_budget,
                "recommendation": recommendation,
                "confidence": confidence,
            },
        }
        # infer=False stores the exact statement. mem0's default LLM extraction
        # (infer=True) can decide a single message isn't worth keeping, which is
        # how an add() "succeeds" yet stores nothing. Fall back if this build of
        # the client doesn't accept the kwarg.
        try:
            await memory_client.add(**add_kwargs, infer=False)
        except TypeError:
            await memory_client.add(**add_kwargs)
        logger.info(
            "[memory] Recorded %s decision for run %s", human_decision, run_id
        )
    except Exception as e:  # noqa: BLE001 — never break the campaign flow
        logger.warning("[memory] Failed to write decision for run %s: %s", run_id, e)
