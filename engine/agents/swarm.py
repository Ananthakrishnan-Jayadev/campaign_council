"""Minimal Continuum-shaped agent framework.

Mirrors the API surface used by the Campaign Council spec:
- BaseAgent(name, model, system_prompt, output_schema, tools)
- MergeStrategy enum
- create_parallel_agent(agents, merge_strategy) -> ParallelAgent

When `shyftlabs-continuum` becomes available these can be swapped 1:1.

Robustness contract for the swarm: ONE agent's failure (exception or schema
violation) must NOT bring down the rest of the run. Each agent runs in its
own task; failures are captured as {"_error": "..."} entries in the merged
result and the swarm reports them so the orchestrator can log/skip.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Type

from pydantic import BaseModel, ValidationError


# ---------------------------------------------------------------------------
# Continuum runtime (shyftlabs-continuum). The 9 LLM-driven agents delegate
# their model calls to orchestrator.agent.BaseAgent + AgentRunner, configured
# stateless (no memory, no session). If the package is not importable we fall
# back to engine.llm so the engine still boots and the canned demo path stays
# alive — see BaseAgent._call_model.
# ---------------------------------------------------------------------------
try:
    from orchestrator.agent import BaseAgent as ContinuumBaseAgent
    from orchestrator.agent import AgentConfig, AgentMemoryConfig
    from orchestrator.agent.runner import AgentRunner

    _CONTINUUM_AVAILABLE = True
except ImportError:  # package not installed yet — degrade to engine.llm
    ContinuumBaseAgent = None  # type: ignore[assignment,misc]
    AgentConfig = None  # type: ignore[assignment,misc]
    AgentMemoryConfig = None  # type: ignore[assignment,misc]
    AgentRunner = None  # type: ignore[assignment,misc]
    _CONTINUUM_AVAILABLE = False


_runner: Optional["AgentRunner"] = None
_continuum_warned = False

# Optional (default OFF): when true, the Moderator — and only the Moderator —
# may SEARCH past human decisions (written by engine.memory) before
# synthesizing its verdict. Writes never happen via the agent; decision memory
# is written explicitly at the human-review gate. Off by default for
# predictable demo behavior; turn on after a few runs have accumulated memory.
ENABLE_DECISION_MEMORY_RETRIEVAL = (
    os.environ.get("ENABLE_DECISION_MEMORY_RETRIEVAL", "false").strip().lower()
    in ("1", "true", "yes", "on")
)
_memory_retrieval_warned = False


def _build_memory_config(name: str):
    """Build the AgentMemoryConfig for a Continuum agent.

    Default: fully stateless (no search, no store) — the project's architecture.
    When ENABLE_DECISION_MEMORY_RETRIEVAL is on, the Moderator is allowed to
    search the shared decision memory (search only; never store). Any failure
    constructing the search config (e.g. Continuum's memory API differs)
    degrades back to the stateless config so the run is never broken.
    """
    if ENABLE_DECISION_MEMORY_RETRIEVAL and _sanitize_name(name) == "moderator":
        try:
            from orchestrator.memory.scopes import MemoryScope  # local import
            return AgentMemoryConfig(
                search_memories=True,
                store_memories=False,
                search_scope=MemoryScope.USER,  # matches user_id="campaign-council"
                search_limit=3,
            )
        except Exception as e:  # noqa: BLE001 — degrade to stateless
            global _memory_retrieval_warned
            if not _memory_retrieval_warned:
                print(
                    f"[swarm] decision-memory retrieval requested but "
                    f"unavailable ({type(e).__name__}: {e}); Moderator runs "
                    f"stateless.",
                    file=sys.stderr,
                )
                _memory_retrieval_warned = True
    return AgentMemoryConfig(
        search_memories=False,
        store_memories=False,
    )


def _sanitize_name(name: str) -> str:
    """Continuum's BaseAgent requires names match [A-Za-z0-9_-]+.

    Research agent display names contain spaces (e.g. 'Channel ROI
    Forecaster'), which fail that validation and trip the engine.llm
    fallback. We slug the name only for Continuum; self.name (the original
    spaced label) is still what gets emitted to SSE events and the UI.
    """
    # 'Channel ROI Forecaster' -> 'channel-roi-forecaster'
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()
    return slug or "agent"


def get_runner() -> "AgentRunner":
    """Lazily build one shared, stateless AgentRunner for the whole engine."""
    global _runner
    if _runner is None:
        _runner = AgentRunner()
    return _runner


async def _run_via_continuum(
    name: str,
    model: str,
    instructions: str,
    user_prompt: str,
    output_schema: Type[BaseModel],
) -> Dict[str, Any]:
    """Run one stateless Continuum agent and return its raw JSON object.

    The caller validates the result against `output_schema`, so this only has
    to surface a dict: Continuum's structured output when present, otherwise
    the text content parsed as JSON. On non-JSON output returns {"_error": ...}
    so the caller's existing fallback path engages unchanged.
    """
    agent = ContinuumBaseAgent(
        name=_sanitize_name(name),
        instructions=instructions,
        model=model,
        output_schema=output_schema,
        memory_config=_build_memory_config(name),
        config=AgentConfig(
            log_to_session=False,
            session_history_turns=0,
        ),
    )
    response = await get_runner().run(agent, user_prompt)

    structured = getattr(response, "structured_output", None)
    if isinstance(structured, BaseModel):
        return structured.model_dump()
    if isinstance(structured, dict):
        return structured

    content = getattr(response, "content", response)
    if isinstance(content, dict):
        return content
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return {
            "_error": "continuum returned non-JSON content",
            "_raw": str(content)[:500],
        }


class MergeStrategy(str, Enum):
    """How the parallel agent combines its members' outputs."""

    STRUCTURED_DICT = "structured_dict"  # {agent_name: output_dict}
    LIST = "list"                        # [output, ...]
    FIRST = "first"                      # first non-error result wins


@dataclass
class BaseAgent:
    """A single LLM-backed agent with a structured output schema.

    The `run(context)` method is the contract: build a user prompt from the
    incoming context, call the LLM, validate against `output_schema`, and
    return a dict. On any failure return {"_error": "..."} — callers must
    tolerate this.
    """

    name: str
    model: str
    system_prompt: str
    output_schema: Type[BaseModel]
    tools: List[Callable[..., Any]] = field(default_factory=list)
    # Optional builder that turns the orchestrator's context dict into the
    # user prompt string. If omitted, json.dumps(context) is used.
    user_prompt_builder: Optional[Callable[[Dict[str, Any]], str]] = None
    # Optional pre-step: run tool calls before LLM to gather grounding data
    # the prompt can reference. Returns extra context for the prompt.
    grounding: Optional[Callable[[Dict[str, Any]], Any]] = None

    async def run(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Run the agent. Returns a dict matching output_schema, or _error."""
        try:
            grounding_data: Any = None
            if self.grounding is not None:
                maybe = self.grounding(context)
                grounding_data = await maybe if asyncio.iscoroutine(maybe) else maybe

            user_prompt = self._build_user_prompt(context, grounding_data)
            raw = await self._call_model(user_prompt)

            if isinstance(raw, dict) and "_error" in raw:
                return self._fallback(context, grounding_data, raw["_error"])

            try:
                validated = self.output_schema(**raw).model_dump()
            except ValidationError as e:
                return self._fallback(context, grounding_data, f"schema validation: {e.errors()[:1]}")

            # Attach any extra non-schema grounding (e.g. forecaster metrics)
            if isinstance(grounding_data, dict) and "metrics" in grounding_data:
                validated["metrics"] = grounding_data["metrics"]
            return validated
        except Exception as e:  # noqa: BLE001 — never crash the swarm
            return {"_error": f"{type(e).__name__}: {e}"}

    async def _call_model(self, user_prompt: str) -> Dict[str, Any]:
        """Drive the LLM for this agent.

        Primary path: Continuum's BaseAgent + AgentRunner (stateless). If
        shyftlabs-continuum is not importable, or a Continuum call raises at
        runtime, we degrade to engine.llm.call_llm_json so the demo still
        produces real output. Either way the return is the raw JSON object the
        agent produced (or {"_error": ...}); the caller validates it against
        output_schema. Verify Continuum is actually answering with the
        standalone Phase 3 test — this fallback is a safety net, not proof.
        """
        from engine.llm import call_llm_json  # local import: avoid cycles

        if _CONTINUUM_AVAILABLE:
            try:
                return await _run_via_continuum(
                    self.name,
                    self.model,
                    self.system_prompt,
                    user_prompt,
                    self.output_schema,
                )
            except Exception as e:  # noqa: BLE001 — degrade to proven llm path
                global _continuum_warned
                if not _continuum_warned:
                    print(
                        f"[swarm] Continuum call failed ({type(e).__name__}: {e}); "
                        f"falling back to engine.llm for this process.",
                        file=sys.stderr,
                    )
                    _continuum_warned = True

        return await call_llm_json(self.model, self.system_prompt, user_prompt)

    def _build_user_prompt(self, context: Dict[str, Any], grounding: Any) -> str:
        if self.user_prompt_builder is not None:
            return self.user_prompt_builder({**context, "_grounding": grounding})
        import json as _json
        return _json.dumps({"context": context, "grounding": grounding}, default=str)

    def _fallback(self, context: Dict[str, Any], grounding: Any, reason: str) -> Dict[str, Any]:
        """Best-effort stub so a malformed agent does not crash the run.

        Includes any sources/metrics we already gathered via tools, so the
        UI still gets real grounding data even when the LLM step failed.
        """
        sources: List[Dict[str, str]] = []
        metrics: Optional[Dict[str, Any]] = None
        if isinstance(grounding, dict):
            sources = grounding.get("sources", []) or []
            metrics = grounding.get("metrics")

        stub: Dict[str, Any] = {
            "summary": f"[{self.name}] analysis unavailable ({reason[:80]}).",
            "findings": [],
            "sources": sources[:3],
            "_error": reason,
        }
        if metrics is not None:
            stub["metrics"] = metrics
        return stub


@dataclass
class ParallelAgent:
    """A swarm of agents executed concurrently."""

    name: str
    members: List[BaseAgent]
    merge_strategy: MergeStrategy = MergeStrategy.STRUCTURED_DICT
    # Optional per-member hooks for event emission. Receives (agent, phase).
    on_member_started: Optional[Callable[[BaseAgent], Any]] = None
    on_member_done: Optional[Callable[[BaseAgent, Dict[str, Any], float], Any]] = None

    async def run(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Run all members in parallel, merge per strategy.

        Returns:
            {"results": <merged>, "timings": {name: seconds}, "errors": {name: msg}}
        """
        async def _one(agent: BaseAgent) -> tuple[str, Dict[str, Any], float]:
            if self.on_member_started is not None:
                maybe = self.on_member_started(agent)
                if asyncio.iscoroutine(maybe):
                    await maybe
            t0 = time.perf_counter()
            try:
                result = await agent.run(context)
            except Exception as e:  # belt and braces
                result = {"_error": f"{type(e).__name__}: {e}"}
            elapsed = time.perf_counter() - t0
            if self.on_member_done is not None:
                maybe = self.on_member_done(agent, result, elapsed)
                if asyncio.iscoroutine(maybe):
                    await maybe
            return agent.name, result, elapsed

        gathered = await asyncio.gather(*[_one(a) for a in self.members])

        timings = {name: round(elapsed, 3) for name, _, elapsed in gathered}
        errors = {name: r["_error"] for name, r, _ in gathered if isinstance(r, dict) and "_error" in r}

        if self.merge_strategy == MergeStrategy.STRUCTURED_DICT:
            merged: Any = {name: r for name, r, _ in gathered}
        elif self.merge_strategy == MergeStrategy.LIST:
            merged = [r for _, r, _ in gathered]
        else:  # FIRST
            merged = next(
                (r for _, r, _ in gathered if not (isinstance(r, dict) and "_error" in r)),
                {},
            )

        return {"results": merged, "timings": timings, "errors": errors}


def create_parallel_agent(
    name: str,
    agents: List[BaseAgent],
    merge_strategy: MergeStrategy = MergeStrategy.STRUCTURED_DICT,
    on_member_started: Optional[Callable[[BaseAgent], Any]] = None,
    on_member_done: Optional[Callable[[BaseAgent, Dict[str, Any], float], Any]] = None,
) -> ParallelAgent:
    """Factory mirroring Continuum's create_parallel_agent."""
    return ParallelAgent(
        name=name,
        members=agents,
        merge_strategy=merge_strategy,
        on_member_started=on_member_started,
        on_member_done=on_member_done,
    )
