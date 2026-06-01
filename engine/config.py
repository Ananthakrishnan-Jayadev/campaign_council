"""Configuration loading and model selection for agents."""

import os
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

# LLM Configuration
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")

# Optional features (default OFF — the core pipeline is unchanged when unset).
# When enabled, a debate agent may delegate back to a research agent mid-debate
# to fill a specific data gap (Continuum-style handoff, engine-orchestrated).
# See engine.orchestrator.run_debate / engine.agents.research.run_research_followup.
DEBATE_HANDOFF_ENABLED = os.getenv("DEBATE_HANDOFF_ENABLED", "").strip().lower() in (
    "1", "true", "yes", "on",
)

# When enabled, one batched LLM call plans the Serper search query for each of
# the 4 search-grounded research agents from the brief, instead of using the
# built-in f-string templates. Falls back to the templates per-agent on any
# failure. See engine.agents.research.plan_research_queries.
RESEARCH_QUERY_PLANNER_ENABLED = os.getenv(
    "RESEARCH_QUERY_PLANNER_ENABLED", ""
).strip().lower() in ("1", "true", "yes", "on")

# Model names (per role)
RESEARCH_MODEL = os.getenv("RESEARCH_MODEL", "ollama/llama3")
DEBATE_MODEL = os.getenv("DEBATE_MODEL", "ollama/llama3")
MODERATOR_MODEL = os.getenv("MODERATOR_MODEL", "ollama/llama3")
GOVERNANCE_MODEL = os.getenv("GOVERNANCE_MODEL", "ollama/llama3")
ACTION_MODEL = os.getenv("ACTION_MODEL", "ollama/llama3")


def model_for(role: Literal["research", "debate", "moderator", "governance", "action"]) -> str:
    """Return the model string for a given role.

    Default: Ollama models.
    Switch to Anthropic Haiku for reasoning-heavy roles via env vars.
    """
    match role:
        case "research":
            return RESEARCH_MODEL
        case "debate":
            return DEBATE_MODEL
        case "moderator":
            return MODERATOR_MODEL
        case "governance":
            return GOVERNANCE_MODEL
        case "action":
            return ACTION_MODEL
        case _:
            return RESEARCH_MODEL
