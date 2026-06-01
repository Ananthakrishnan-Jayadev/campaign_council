"""Research agents for the Campaign Council.

Five `BaseAgent` configs run in parallel via a `ParallelAgent` swarm with
`MergeStrategy.STRUCTURED_DICT`. Four of them ground in live Serper search
results; the Channel ROI Forecaster grounds in canned historical CAC data.

Every agent's prompt obeys this rule:
    "Use your tool to gather current information before analysis. Cite specific
     sources. Do not rely on training data for current market conditions."
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from pydantic import BaseModel

from engine.config import model_for
from engine.agents.swarm import (
    BaseAgent,
    MergeStrategy,
    ParallelAgent,
    create_parallel_agent,
)
from engine.tools.serper import serper_search
from engine.tools.cac import historical_cac_lookup


# ---------------------------------------------------------------------------
# Output schema (shared by all 5 research agents)
# ---------------------------------------------------------------------------

class Source(BaseModel):
    """Source citation for research findings."""
    title: str
    url: str


class ResearchResult(BaseModel):
    """Structured output for every research agent.

    `findings` are short, declarative bullets. `sources` cite the URLs the
    agent actually inspected via its tool; agents are instructed not to
    fabricate URLs.
    """
    summary: str
    findings: List[str]
    sources: List[Source]


# ---------------------------------------------------------------------------
# Shared prompt language
# ---------------------------------------------------------------------------

_TOOL_RULE = (
    "Use your tool to gather current information BEFORE analysis. "
    "Cite specific sources by URL. Do NOT rely on training data for current "
    "market conditions. If the tool returned no results, say so explicitly "
    "in the summary rather than inventing numbers."
)

_JSON_RULE = (
    "Respond with ONLY a JSON object matching this schema, no prose, no "
    "code fences:\n"
    '{"summary": str, "findings": [str, ...], "sources": [{"title": str, "url": str}, ...]}'
)


def _build_user_prompt_with_search(role: str) -> Any:
    """Return a builder that interpolates the brief + Serper grounding."""

    def builder(ctx: Dict[str, Any]) -> str:
        brief = ctx.get("brief") or ctx
        grounding = ctx.get("_grounding") or {}
        results = grounding.get("results", [])
        sources_block = "\n".join(
            f"- [{r.get('title', '')}]({r.get('link', '')}) — {r.get('snippet', '')}"
            for r in results[:8]
        ) or "(no Serper results)"
        return (
            f"You are the {role}. Analyze the following campaign brief and the "
            f"search results below, then produce your structured finding.\n\n"
            f"BRIEF:\n{json.dumps(brief, indent=2)}\n\n"
            f"SEARCH RESULTS (use these as your sources):\n{sources_block}\n\n"
            f"{_JSON_RULE}"
        )

    return builder


def _build_user_prompt_with_cac(role: str) -> Any:
    """Builder for the ROI Forecaster — grounding comes from CAC lookup."""

    def builder(ctx: Dict[str, Any]) -> str:
        brief = ctx.get("brief") or ctx
        grounding = ctx.get("_grounding") or {}
        metrics = grounding.get("metrics", {})
        metrics_block = "\n".join(
            f"- {ch}: CAC=${m['cac']}, ROI={m['roi']}x, n={m['sampleSize']}, "
            f"window={m['dateRange']} — {m.get('notes', '')}"
            for ch, m in metrics.items()
        ) or "(no CAC data)"
        return (
            f"You are the {role}. Use the CAC benchmarks below — these are "
            f"Northwind's internal 2024-Q2 attribution data (n=4,130 across "
            f"four channels), not live numbers. Cite specific dollar/multiple "
            f"figures from the table to forecast channel ROI for this brief.\n\n"
            f"Open your summary with a clause acknowledging the data window "
            f"(e.g., 'Based on 2024-Q2 internal benchmarks...').\n\n"
            f"BRIEF:\n{json.dumps(brief, indent=2)}\n\n"
            f"HISTORICAL CAC DATA (this IS your tool output — cite it):\n"
            f"{metrics_block}\n\n"
            f"{_JSON_RULE}\n"
            f"Note: for the Forecaster, 'sources' may be empty; the CAC table "
            f"is your grounding."
        )

    return builder


# The 4 search-grounded agents (the Forecaster grounds in CAC data, not search).
_SEARCH_AGENT_NAMES = (
    "Audience Analyst",
    "Creative Strategist",
    "Competitive Spend Analyst",
    "Compliance Reviewer",
)


def _resolve_query(ctx: Dict[str, Any], agent_name: str, default: str) -> str:
    """Pick the Serper query for a grounding step.

    Precedence: an explicit single `query_override` (debate-handoff follow-up)
    wins; then a per-agent `planned_queries[agent_name]` from the optional query
    planner; then the built-in template default. When neither optional input is
    present the default template is used exactly as before — so both features
    are purely additive.
    """
    override = ctx.get("query_override")
    if isinstance(override, str) and override.strip():
        return override.strip()
    planned = (ctx.get("planned_queries") or {}).get(agent_name)
    if isinstance(planned, str) and planned.strip():
        return planned.strip()
    return default


# ---------------------------------------------------------------------------
# Tool-grounding helpers (run BEFORE the LLM step inside BaseAgent.run)
# ---------------------------------------------------------------------------

async def _ground_audience(ctx: Dict[str, Any]) -> Dict[str, Any]:
    brief = ctx.get("brief") or ctx
    q = _resolve_query(ctx, "Audience Analyst", (
        f"{brief.get('product', '')} target audience demographics "
        f"{brief.get('objective', '')}"
    ))
    results = await serper_search(q, num=6)
    return {"query": q, "results": results, "sources": _to_sources(results)}


async def _ground_creative(ctx: Dict[str, Any]) -> Dict[str, Any]:
    brief = ctx.get("brief") or ctx
    q = _resolve_query(ctx, "Creative Strategist", (
        f"creative trends for {brief.get('objective', 'retail campaign')} "
        f"{brief.get('product', '')} 2024"
    ))
    results = await serper_search(q, num=6)
    return {"query": q, "results": results, "sources": _to_sources(results)}


async def _ground_competitive(ctx: Dict[str, Any]) -> Dict[str, Any]:
    brief = ctx.get("brief") or ctx
    q = _resolve_query(ctx, "Competitive Spend Analyst", (
        f"retail media competitor spend 2024 {brief.get('product', '')} "
        f"share of voice"
    ))
    results = await serper_search(q, num=6)
    return {"query": q, "results": results, "sources": _to_sources(results)}


async def _ground_compliance(ctx: Dict[str, Any]) -> Dict[str, Any]:
    brief = ctx.get("brief") or ctx
    q = _resolve_query(ctx, "Compliance Reviewer", (
        f"FTC advertising compliance guidelines 2024 {brief.get('product', '')} "
        f"disclosure"
    ))
    results = await serper_search(q, num=6)
    return {"query": q, "results": results, "sources": _to_sources(results)}


def _ground_forecaster(ctx: Dict[str, Any]) -> Dict[str, Any]:
    brief = ctx.get("brief") or ctx
    channels = [c.get("name") for c in brief.get("proposedChannels", []) if c.get("name")]
    if not channels:
        channels = ["Meta", "Google", "TikTok", "Walmart Connect"]
    metrics = historical_cac_lookup(channels)
    return {"metrics": metrics, "sources": []}


def _to_sources(results: List[Dict[str, str]]) -> List[Dict[str, str]]:
    return [
        {"title": r.get("title", "")[:200], "url": r.get("link", "")}
        for r in (results or [])
        if r.get("link")
    ][:5]


# ---------------------------------------------------------------------------
# The 5 research agents
# ---------------------------------------------------------------------------

def build_audience_analyst() -> BaseAgent:
    return BaseAgent(
        name="Audience Analyst",
        model=model_for("research"),
        system_prompt=(
            "You are the Audience Analyst on a retail-media Campaign Council. "
            "Your job: characterize the target audience for the brief — "
            "demographics, behaviors, channel affinities, seasonal triggers. "
            f"{_TOOL_RULE} Keep findings tight (5 max), concrete, and tied to "
            "what the search results actually say."
        ),
        output_schema=ResearchResult,
        tools=[serper_search],
        grounding=_ground_audience,
        user_prompt_builder=_build_user_prompt_with_search("Audience Analyst"),
    )


def build_creative_strategist() -> BaseAgent:
    return BaseAgent(
        name="Creative Strategist",
        model=model_for("research"),
        system_prompt=(
            "You are the Creative Strategist. Identify the creative direction, "
            "format mix, and brand opportunities that the search results "
            "support for this brief. "
            f"{_TOOL_RULE} Prefer findings about format (video length, hook "
            "style, channel-native conventions) over generic advice."
        ),
        output_schema=ResearchResult,
        tools=[serper_search],
        grounding=_ground_creative,
        user_prompt_builder=_build_user_prompt_with_search("Creative Strategist"),
    )


def build_competitive_spend_analyst() -> BaseAgent:
    return BaseAgent(
        name="Competitive Spend Analyst",
        model=model_for("research"),
        system_prompt=(
            "You are the Competitive Spend Analyst. Read the search results "
            "for signals about competitor activity, share of voice, CPM "
            "trends, and seasonal pullbacks relevant to this brief. "
            f"{_TOOL_RULE} If results are thin, say so — do not extrapolate."
        ),
        output_schema=ResearchResult,
        tools=[serper_search],
        grounding=_ground_competitive,
        user_prompt_builder=_build_user_prompt_with_search("Competitive Spend Analyst"),
    )


def build_channel_roi_forecaster() -> BaseAgent:
    return BaseAgent(
        name="Channel ROI Forecaster",
        model=model_for("research"),
        system_prompt=(
            "You are the Channel ROI Forecaster. You DO NOT search the web. "
            "Your only tool is the historical CAC table provided in the user "
            "message — Northwind's internal 2024-Q2 attribution data "
            "(n=4,130 across four channels), not live numbers. For each "
            "proposed channel, quote the CAC and ROI numbers and forecast how "
            "they likely play out for this brief. Use specific dollar/multiple "
            "figures from the table. Open your summary with a clause "
            "acknowledging the data window (e.g., 'Based on 2024-Q2 internal "
            "benchmarks...'). Do NOT invent numbers not present in the table."
        ),
        output_schema=ResearchResult,
        tools=[historical_cac_lookup],
        grounding=_ground_forecaster,
        user_prompt_builder=_build_user_prompt_with_cac("Channel ROI Forecaster"),
    )


def build_compliance_reviewer() -> BaseAgent:
    return BaseAgent(
        name="Compliance Reviewer",
        model=model_for("research"),
        system_prompt=(
            "You are the Compliance Reviewer. Identify any FTC/brand-safety/"
            "claim-substantiation concerns specific to this brief and product "
            "category. "
            f"{_TOOL_RULE} If you flag a concern, mention the rule or guideline "
            "and link the source.\n\n"
            "Grade every concern by severity so downstream policy code reacts "
            "correctly:\n"
            "- BLOCKER (rare): only for genuinely disqualifying problems — an "
            "illegal or prohibited product/claim, a banned category, or "
            "something flatly non-compliant or unsafe. Use one of these exact "
            "words ONLY when you truly mean it: 'prohibited', 'illegal', "
            "'banned', 'non-compliant', 'unsafe', 'fails compliance'. A blocker "
            "VETOES the entire campaign, so never use these words for routine "
            "issues.\n"
            "- ADVISORY (common): routine compliance hygiene a human should "
            "note but that does NOT disqualify the campaign — needed "
            "disclosures, claim substantiation, age-gating or restricted-use "
            "notes. Use neutral phrasing like 'requires disclosure', 'needs "
            "substantiation', 'compliance concern', or 'restricted use'. These "
            "route to human review, not a veto.\n"
            "Default to ADVISORY. Reserve BLOCKER wording for cases that should "
            "genuinely stop the campaign."
        ),
        output_schema=ResearchResult,
        tools=[serper_search],
        grounding=_ground_compliance,
        user_prompt_builder=_build_user_prompt_with_search("Compliance Reviewer"),
    )


# ---------------------------------------------------------------------------
# Research agent registry + follow-up runner (used by the optional debate
# handoff feature — see engine.orchestrator.run_debate). A debate agent can
# delegate back to one named researcher mid-debate to fill a specific gap.
# ---------------------------------------------------------------------------

_RESEARCH_BUILDERS = {
    "Audience Analyst": build_audience_analyst,
    "Creative Strategist": build_creative_strategist,
    "Competitive Spend Analyst": build_competitive_spend_analyst,
    "Channel ROI Forecaster": build_channel_roi_forecaster,
    "Compliance Reviewer": build_compliance_reviewer,
}

# Public tuple of canonical names, used to constrain what a debater may request.
RESEARCH_AGENT_NAMES = tuple(_RESEARCH_BUILDERS.keys())


def resolve_research_target(name: str) -> str | None:
    """Map a (possibly loose) requested name to a canonical research agent.

    The LLM may say "Competitive Spend" or "competitive spend analyst"; we
    match case-insensitively, then fall back to a substring match. Returns the
    canonical name, or None if nothing matches (caller treats None as a no-op).
    """
    if not name:
        return None
    norm = name.strip().lower()
    for canonical in _RESEARCH_BUILDERS:
        if canonical.lower() == norm:
            return canonical
    for canonical in _RESEARCH_BUILDERS:
        if norm in canonical.lower() or canonical.lower() in norm:
            return canonical
    return None


async def run_research_followup(
    target_agent: str,
    query: str,
    brief: Dict[str, Any] | None,
) -> tuple[str | None, Dict[str, Any] | None]:
    """Run a single research agent again to fill a debate-time gap.

    Returns (canonical_name, result_dict). On an unknown target returns
    (None, None) so the caller can skip silently. Reuses the standard
    BaseAgent.run path, so the result has the usual summary/findings/sources
    (and metrics for the Forecaster). `query`, when provided, overrides the
    agent's default grounding query via the `query_override` context key.
    """
    canonical = resolve_research_target(target_agent)
    if canonical is None:
        return None, None
    agent = _RESEARCH_BUILDERS[canonical]()
    ctx: Dict[str, Any] = {"brief": brief or {}}
    if query:
        ctx["query_override"] = query
    result = await agent.run(ctx)
    return canonical, result


# ---------------------------------------------------------------------------
# Optional query planner (one batched LLM call -> per-agent Serper queries).
# Gated by RESEARCH_QUERY_PLANNER_ENABLED; falls back to templates per-agent.
# ---------------------------------------------------------------------------

_PLANNER_SYSTEM = (
    "You are a search-query planner for a retail-media Campaign Council. Given "
    "a campaign brief, write ONE focused Google search query for each named "
    "research agent that will surface current, specific, citable information "
    "for that agent's job. Queries should be concise (no boolean operators), "
    "specific to the product and objective, and current. Do NOT answer the "
    "research — only produce the queries."
)


async def plan_research_queries(brief: Dict[str, Any] | None) -> Dict[str, str]:
    """Plan one Serper query per search-grounded agent in a single LLM call.

    Returns a dict {agent_name: query} restricted to known search agents.
    Returns {} on ANY failure (bad JSON, LLM error, etc.) so callers fall back
    to the built-in templates. Never raises.
    """
    from engine.llm import call_llm_json  # local import: avoid import cycles
    from engine.config import model_for

    try:
        agents_block = "\n".join(f"- {n}" for n in _SEARCH_AGENT_NAMES)
        keys = ", ".join(f'"{n}"' for n in _SEARCH_AGENT_NAMES)
        user_prompt = (
            f"BRIEF:\n{json.dumps(brief or {}, indent=2)}\n\n"
            f"RESEARCH AGENTS (write one query for each):\n{agents_block}\n\n"
            "Respond with ONLY a JSON object mapping each agent name to its "
            f"query string, no prose, no code fences:\n{{{keys}: ...}}"
        )
        raw = await call_llm_json(model_for("research"), _PLANNER_SYSTEM, user_prompt)
        if not isinstance(raw, dict) or "_error" in raw:
            return {}
        planned: Dict[str, str] = {}
        for name in _SEARCH_AGENT_NAMES:
            q = raw.get(name)
            if isinstance(q, str) and q.strip():
                planned[name] = q.strip()
        return planned
    except Exception:  # noqa: BLE001 — planning is best-effort; templates cover us
        return {}


# ---------------------------------------------------------------------------
# Swarm factory
# ---------------------------------------------------------------------------

def build_research_swarm(
    on_started=None,
    on_done=None,
) -> ParallelAgent:
    """Build the 5-agent research swarm with per-member event hooks."""
    return create_parallel_agent(
        name="Research Swarm",
        agents=[
            build_audience_analyst(),
            build_creative_strategist(),
            build_competitive_spend_analyst(),
            build_channel_roi_forecaster(),
            build_compliance_reviewer(),
        ],
        merge_strategy=MergeStrategy.STRUCTURED_DICT,
        on_member_started=on_started,
        on_member_done=on_done,
    )


# ---------------------------------------------------------------------------
# Legacy single-agent class shims (kept so orchestrator imports do not break
# if other code still references them directly). Each wraps the BaseAgent.
# ---------------------------------------------------------------------------

class _AgentShim:
    _builder = staticmethod(lambda: None)  # type: ignore[assignment]

    def __init__(self) -> None:
        self._agent: BaseAgent = self.__class__._builder()
        self.model = self._agent.model

    async def run(self, brief: Dict[str, Any]) -> Dict[str, Any]:
        return await self._agent.run({"brief": brief})


class AudienceAnalyst(_AgentShim):
    _builder = staticmethod(build_audience_analyst)


class CreativeStrategist(_AgentShim):
    _builder = staticmethod(build_creative_strategist)


class CompetitiveSpendAnalyst(_AgentShim):
    _builder = staticmethod(build_competitive_spend_analyst)


class ChannelROIForecaster(_AgentShim):
    _builder = staticmethod(build_channel_roi_forecaster)


class ComplianceReviewer(_AgentShim):
    _builder = staticmethod(build_compliance_reviewer)
