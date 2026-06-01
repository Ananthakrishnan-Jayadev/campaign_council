"""Pydantic models for the Campaign Council event stream.

This module defines the canonical schema for all events emitted by the Engine.
The UI is built against the JSON these models serialize to. One definition
of the schema, in code.

All models follow the exact field names and casing specified in CONTRACT.md.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class Source(BaseModel):
    """Source citation for research findings."""
    title: str
    url: str


class ResearchPayload(BaseModel):
    """Payload for research phase events."""
    message: Optional[str] = None  # For started/running status
    summary: Optional[str] = None  # For done status
    findings: Optional[List[str]] = None  # For done status
    sources: Optional[List[Source]] = None  # For done status
    metrics: Optional[Dict[str, Any]] = None  # For done status (Channel ROI Forecaster)


class DebatePayload(BaseModel):
    """Payload for debate phase events."""
    speaker: str  # "Bull" or "Bear"
    round: int  # 1 or 2
    argument: str


class ChannelAllocation(BaseModel):
    """Channel budget allocation in moderator plan."""
    name: str
    budget: int
    rationale: str


class ModeratorPlan(BaseModel):
    """Moderator's recommended plan."""
    channels: List[ChannelAllocation]
    gating: str


class ModeratorPayload(BaseModel):
    """Payload for moderator phase events."""
    recommendation: str  # "pursue" | "pursue_with_conditions" | "do_not_pursue"
    confidence: int  # 0 to 100
    rationale: str
    plan: ModeratorPlan


class PolicyCheck(BaseModel):
    """Policy check result in governance."""
    name: str
    result: str  # "pass" or "fail"
    detail: str


class GovernancePayload(BaseModel):
    """Payload for governance phase events."""
    decision: str  # "approved" | "needs_review" | "vetoed"
    reason: str
    checks: List[PolicyCheck]
    requiresHumanReview: bool


class HumanReviewPayload(BaseModel):
    """Payload for human_review phase events."""
    status: str  # "waiting" | "approved" | "rejected"
    recommendationSummary: str


class ActionPayload(BaseModel):
    """Payload for action phase events."""
    message: Optional[str] = None  # For started status
    system: Optional[str] = None  # For done status: "Meta" | "Walmart Connect" | "Tracking" | "Comms"
    title: Optional[str] = None  # For done status
    preview: Optional[str] = None  # For done status
    artifactId: Optional[str] = None  # For done status


class Event(BaseModel):
    """Event envelope - the canonical shape for all events."""
    eventId: str = Field(default_factory=lambda: str(uuid4()))
    ts: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")
    runId: str
    phase: str  # "system" | "research" | "debate" | "moderator" | "governance" | "human_review" | "action"
    agentName: str
    status: str  # "started" | "running" | "done" | "error" | "approved" | "vetoed" | "needs_review"
    payload: Dict[str, Any]


def make_event(
    phase: str,
    agentName: str,
    status: str,
    payload: Dict[str, Any],
    runId: str
) -> Event:
    """Factory function to create an Event with default fields."""
    return Event(
        eventId=str(uuid4()),
        ts=datetime.utcnow().isoformat() + "Z",
        runId=runId,
        phase=phase,
        agentName=agentName,
        status=status,
        payload=payload
    )
