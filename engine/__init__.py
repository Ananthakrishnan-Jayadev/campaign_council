"""Campaign Council Engine package.

This package provides the FastAPI server, agent orchestration,
and policy evaluation for the Campaign Council multi-agent system.
"""

from .config import model_for, OLLAMA_BASE_URL, ANTHROPIC_API_KEY, SERPER_API_KEY
from .event_adapter import create_event_stream, EventStream
from .policy import evaluate_policy

__all__ = [
    "model_for",
    "OLLAMA_BASE_URL",
    "ANTHROPIC_API_KEY",
    "SERPER_API_KEY",
    "create_event_stream",
    "EventStream",
    "evaluate_policy",
]
