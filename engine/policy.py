"""Deterministic policy evaluation for the governance phase.

This module is the AUTHORITATIVE source of truth for the campaign's policy
verdict. The Gatekeeper LLM only narrates the result; it never decides.

Tiers are calibrated so the demo brief ($180K) lands in the review tier:
    <= AUTO_BUDGET_MAX  : auto-approve tier
    <= REVIEW_BUDGET_MAX: needs_review tier (human pause)
    >  REVIEW_BUDGET_MAX: block tier (vetoed)

`evaluate_policy` accepts an optional `research_packet` so the Compliance
Reviewer's findings can drive the brand-safety check deterministically.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from shared.events import PolicyCheck


# ---------------------------------------------------------------------------
# Tier constants
# ---------------------------------------------------------------------------

AUTO_BUDGET_MAX = 150_000      # <= 150K  -> auto
REVIEW_BUDGET_MAX = 250_000    # 150K-250K -> review; > 250K -> block

CHANNEL_CONCENTRATION_MAX = 0.50  # no single channel > 50% of total

# Brand-safety severity tiers.
#
# BLOCKER words are genuine brand-unsafe / illegal / actual-violation signals.
# A blocker fails the Brand Safety check and forces a veto.
#
# ADVISORY words are routine compliance hygiene — disclosures, claim
# substantiation, restricted-use notes — that almost every ad legitimately
# triggers. These must NOT veto. Instead they keep the Brand Safety check
# PASSING but escalate the run to human review (and flow into the Comms
# legal-review section), which is exactly what the human-in-the-loop is for.
#
# Kept deliberately tight so casual cautionary phrasing ("avoid any
# misleading claims") routes to review rather than nuking the campaign.
_BRAND_SAFETY_BLOCKERS = (
    "prohibited",
    "illegal",
    "banned",
    "non-compliant",
    "noncompliant",
    "fails compliance",
    "unsafe",
)

_BRAND_SAFETY_ADVISORIES = (
    "requires disclosure",
    "disclosure",
    "substantiation",
    "substantiate",
    "claim substantiation",
    "compliance concern",
    "compliance issue",
    "restricted",
    "brand safety",
    "violation",
    "misleading",
    "deceptive",
    "needs review",
    "review required",
)

# Sentinel prefix on a PASSING Brand Safety check's detail so `decide()` can
# tell a clean pass from a non-blocking advisory without changing PolicyCheck's
# schema (result stays "pass"/"fail" per the contract).
_ADVISORY_PREFIX = "Advisory (non-blocking)"


def _classify_finding(text: str) -> Optional[str]:
    """Classify one finding string as 'blocker', 'advisory', or None.

    Blockers take precedence over advisories within a single finding.
    """
    low = (text or "").lower()
    for flag in _BRAND_SAFETY_BLOCKERS:
        if flag in low:
            return "blocker"
    for flag in _BRAND_SAFETY_ADVISORIES:
        if flag in low:
            return "advisory"
    return None


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def budget_tier(total_budget: int) -> str:
    """Return 'auto', 'review', or 'block' for a given budget."""
    if total_budget <= AUTO_BUDGET_MAX:
        return "auto"
    if total_budget <= REVIEW_BUDGET_MAX:
        return "review"
    return "block"


def evaluate_policy(
    brief: Dict[str, Any],
    verdict: Dict[str, Any],
    research_packet: Optional[Dict[str, Any]] = None,
) -> List[PolicyCheck]:
    """Evaluate the campaign against deterministic policy rules.

    Args:
        brief: campaign brief — uses `totalBudget` and `proposedChannels`.
        verdict: moderator verdict — uses `plan.channels` for the real
            allocation that the campaign would actually run.
        research_packet: optional dict of research results keyed by agent.
            The Compliance Reviewer's findings are scanned with severity tiers:
            a BLOCKER word fails the Brand Safety check (-> veto); an ADVISORY
            word keeps it passing but escalates the run to human review.

    Returns:
        List of PolicyCheck records (pass/fail, name, detail).
    """
    checks: List[PolicyCheck] = []

    total_budget = int(brief.get("totalBudget", 0))
    plan_channels = (verdict.get("plan", {}) or {}).get("channels", []) or []

    # --- Check 1: Budget Tier ----------------------------------------------
    tier = budget_tier(total_budget)
    if tier == "auto":
        checks.append(PolicyCheck(
            name="Budget Tier",
            result="pass",
            detail=(
                f"Budget ${total_budget:,} is within auto-approve tier "
                f"(<= ${AUTO_BUDGET_MAX:,})."
            ),
        ))
    elif tier == "review":
        checks.append(PolicyCheck(
            name="Budget Tier",
            result="pass",
            detail=(
                f"Budget ${total_budget:,} is in the review tier "
                f"(${AUTO_BUDGET_MAX:,}-${REVIEW_BUDGET_MAX:,}); "
                f"human approval required."
            ),
        ))
    else:  # block
        checks.append(PolicyCheck(
            name="Budget Tier",
            result="fail",
            detail=(
                f"Budget ${total_budget:,} exceeds the block threshold "
                f"of ${REVIEW_BUDGET_MAX:,}; cannot be auto-approved."
            ),
        ))

    # --- Check 2: Channel Allocation (no channel > 50% of total) -----------
    over_allocation: Optional[Dict[str, Any]] = None
    for ch in plan_channels:
        cb = int(ch.get("budget", 0) or 0)
        if total_budget > 0 and cb > total_budget * CHANNEL_CONCENTRATION_MAX:
            over_allocation = {
                "name": ch.get("name", "?"),
                "budget": cb,
                "pct": (cb / total_budget) * 100,
            }
            break

    if over_allocation is not None:
        checks.append(PolicyCheck(
            name="Channel Allocation",
            result="fail",
            detail=(
                f"Channel {over_allocation['name']} allocated "
                f"${over_allocation['budget']:,} "
                f"({over_allocation['pct']:.1f}%) exceeds the "
                f"{int(CHANNEL_CONCENTRATION_MAX*100)}% concentration limit."
            ),
        ))
    else:
        checks.append(PolicyCheck(
            name="Channel Allocation",
            result="pass",
            detail=(
                f"All channels within "
                f"{int(CHANNEL_CONCENTRATION_MAX*100)}% concentration limit."
            ),
        ))

    # --- Check 3: Brand Safety (severity-tiered) --------------------------
    # A genuine BLOCKER fails the check (-> veto). A routine ADVISORY keeps the
    # check passing but is marked so `decide()` escalates to human review
    # rather than vetoing. This stops normal disclosure/substantiation notes
    # (which the Compliance Reviewer raises on nearly every brief) from nuking
    # the campaign.
    blocker_hit: Optional[str] = None
    advisory_hit: Optional[str] = None

    def _scan(findings_list: List[Any]) -> None:
        nonlocal blocker_hit, advisory_hit
        for f in findings_list or []:
            sev = _classify_finding(f)
            if sev == "blocker" and blocker_hit is None:
                blocker_hit = f
            elif sev == "advisory" and advisory_hit is None:
                advisory_hit = f

    if research_packet:
        compliance = research_packet.get("Compliance Reviewer") or {}
        findings = compliance.get("findings", []) if isinstance(compliance, dict) else []
        _scan(findings)

    # Also accept a direct field on the brief for explicit overrides/tests.
    _scan(brief.get("compliance_findings", []) or [])

    if blocker_hit:
        checks.append(PolicyCheck(
            name="Brand Safety",
            result="fail",
            detail=f"Blocking concern from Compliance Reviewer: \"{blocker_hit[:160]}\"",
        ))
    elif advisory_hit:
        checks.append(PolicyCheck(
            name="Brand Safety",
            result="pass",
            detail=(
                f"{_ADVISORY_PREFIX} — Compliance Reviewer raised a routine "
                f"item that warrants human review, not a veto: "
                f"\"{advisory_hit[:140]}\""
            ),
        ))
    else:
        checks.append(PolicyCheck(
            name="Brand Safety",
            result="pass",
            detail="No brand-safety concerns surfaced by Compliance Reviewer.",
        ))

    return checks


def decide(checks: List[PolicyCheck], total_budget: int) -> Dict[str, Any]:
    """Derive the final governance decision from policy checks.

    Order of precedence (code, not LLM):
        1. Any fail (a blocker) -> vetoed
        2. Budget tier == review -> needs_review
        3. A non-blocking compliance advisory -> needs_review
        4. Otherwise -> approved
    """
    has_failures = any(c.result == "fail" for c in checks)
    if has_failures:
        first_fail = next(c for c in checks if c.result == "fail")
        return {
            "decision": "vetoed",
            "reason": f"{first_fail.name}: {first_fail.detail}",
            "requiresHumanReview": False,
        }

    if budget_tier(total_budget) == "review":
        return {
            "decision": "needs_review",
            "reason": "Budget tier requires human approval.",
            "requiresHumanReview": True,
        }

    # A passing-but-advisory Brand Safety check still deserves a human glance.
    has_advisory = any(
        c.result == "pass" and (c.detail or "").startswith(_ADVISORY_PREFIX)
        for c in checks
    )
    if has_advisory:
        return {
            "decision": "needs_review",
            "reason": "A non-blocking compliance advisory requires human review.",
            "requiresHumanReview": True,
        }

    return {
        "decision": "approved",
        "reason": "All checks passed; budget below review threshold.",
        "requiresHumanReview": False,
    }


if __name__ == "__main__":
    # CLI smoke test
    demo_brief = {
        "totalBudget": 180_000,
        "proposedChannels": [
            {"name": "Meta", "budget": 80_000},
            {"name": "TikTok", "budget": 30_000},
            {"name": "Walmart Connect", "budget": 40_000},
            {"name": "Google", "budget": 30_000},
        ],
    }
    demo_verdict = {
        "plan": {
            "channels": [
                {"name": "Meta", "budget": 79_200},
                {"name": "Walmart Connect", "budget": 39_600},
                {"name": "Google", "budget": 30_600},
                {"name": "TikTok", "budget": 30_600},
            ]
        }
    }
    results = evaluate_policy(demo_brief, demo_verdict)
    for r in results:
        print(f"{r.name}: {r.result} — {r.detail}")
    print("DECISION:", decide(results, demo_brief["totalBudget"]))
