"""Action agents for the Campaign Council.

Each agent is connected to its dedicated MCP stdio server. The agent pulls
its arguments from the approved moderator plan, invokes the MCP tool, and
returns an `ActionResult` shaped for the action event payload:
`{system, title, preview, artifactId}`.

These agents intentionally do NOT call an LLM. The action phase is the
execution stage — the plan has already been argued and approved upstream.
Keeping LLMs out of this hop makes the demo deterministic and removes a
late-stage failure mode.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from engine.mcp_client import call_mcp_tool


# ---------------------------------------------------------------------------
# Helpers — extract args from the moderator's approved plan
# ---------------------------------------------------------------------------

def _channel_budget(plan: Dict[str, Any], channel_name: str) -> int:
    """Return budget USD allocated to `channel_name` in the plan."""
    for ch in (plan or {}).get("channels", []) or []:
        if (ch.get("name") or "").lower() == channel_name.lower():
            return int(ch.get("budget", 0) or 0)
    return 0


def _campaign_label(brief: Dict[str, Any]) -> str:
    """Derive a human campaign name from the brief."""
    product = (brief or {}).get("product") or "Untitled product"
    objective = (brief or {}).get("objective") or "Launch"
    return f"{objective} — {product}"


def _objective(brief: Dict[str, Any]) -> str:
    return (brief or {}).get("objective") or "launch"


def _audience(brief: Dict[str, Any]) -> str:
    """Derive a product-relevant audience description from the brief."""
    product = (brief or {}).get("product") or "the product"
    return f"US shoppers, adults 18-49, in-market for {product}"


def _sku(brief: Dict[str, Any]) -> str:
    """Derive a SKU slug from the product name (e.g. 'premium-notebooks-8-pack')."""
    product = (brief or {}).get("product") or "product"
    slug = re.sub(r"[^a-z0-9]+", "-", product.lower()).strip("-")[:40]
    return slug or "product"


# ---------------------------------------------------------------------------
# Common action-result shape
# ---------------------------------------------------------------------------

def _action_result(
    system: str,
    title: str,
    preview: str,
    artifact_id: str,
    raw: Dict[str, Any],
    error: Optional[str] = None,
) -> Dict[str, Any]:
    out = {
        "system": system,
        "title": title,
        "preview": preview,
        "artifactId": artifact_id,
        "raw": raw,
    }
    if error:
        out["error"] = error
    return out


# ---------------------------------------------------------------------------
# Meta Ads
# ---------------------------------------------------------------------------

class MetaAdsAgent:
    """Creates a draft Meta campaign via the Meta Ads MCP server."""

    name = "Meta Ads Agent"
    system = "Meta"
    mcp_server = "mcp/meta_ads_mcp.py"
    tool_name = "meta_ads_create_campaign"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        budget = _channel_budget(plan, "Meta")
        args = {
            "campaign_name": _campaign_label(brief),
            "objective": _objective(brief),
            "budget": budget,
            "audience": _audience(brief),
            "creative_format": "video_15s",
        }
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Meta campaign draft (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        cid = result.get("campaign_id", "")
        return _action_result(
            self.system,
            f"Meta campaign draft created: {cid}",
            (
                f"${budget:,} allocated. {result.get('audience_summary', '')[:140]} "
                f"Draft: {result.get('draft_url', '')}"
            ),
            cid,
            result,
        )


# ---------------------------------------------------------------------------
# Walmart Connect
# ---------------------------------------------------------------------------

class WalmartConnectAgent:
    """Creates a draft Walmart Connect campaign via its MCP server."""

    name = "Walmart Connect Agent"
    system = "Walmart Connect"
    mcp_server = "mcp/walmart_connect_mcp.py"
    tool_name = "walmart_connect_create_campaign"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        budget = _channel_budget(plan, "Walmart Connect")
        args = {
            "campaign_name": _campaign_label(brief),
            "objective": _objective(brief),
            "budget": budget,
            "sku": _sku(brief),
            "duration_weeks": int(brief.get("durationWeeks", 6)),
        }
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Walmart Connect draft (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        cid = result.get("campaign_id", "")
        placements: List[Dict[str, Any]] = result.get("placements", []) or []
        place_str = ", ".join(p.get("surface", "?") for p in placements[:3])
        return _action_result(
            self.system,
            f"Walmart Connect draft: {cid}",
            f"${budget:,} across {len(placements)} placements ({place_str}).",
            cid,
            result,
        )


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------

class TrackingAgent:
    """Configures UTM scheme + pixel via the Tracking MCP server."""

    name = "Tracking Agent"
    system = "Tracking"
    mcp_server = "mcp/tracking_mcp.py"
    tool_name = "tracking_configure"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        channels = [c.get("name") for c in (plan.get("channels") or []) if c.get("name")]
        if not channels:
            channels = [c.get("name") for c in (brief.get("proposedChannels") or [])]
        args = {
            "campaign_name": _campaign_label(brief),
            "channels": channels,
            "objective": _objective(brief),
        }
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Tracking configuration (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        bi_id = result.get("bi_registration_id", "")
        events = ", ".join((result.get("pixel_config") or {}).get("events", [])[:4])
        return _action_result(
            self.system,
            f"Tracking configured: {bi_id}",
            (
                f"UTMs provisioned for {len(channels)} channels. "
                f"Pixel events: {events}."
            ),
            bi_id,
            result,
        )


# ---------------------------------------------------------------------------
# Comms
# ---------------------------------------------------------------------------

class CommsAgent:
    """Creates Slack channel + Gmail draft via the Comms MCP server."""

    name = "Comms Agent"
    system = "Comms"
    mcp_server = "mcp/comms_mcp.py"
    tool_name = "comms_create_all"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
        company: str = "Northwind Coffee",
        compliance_findings: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        args = {
            "campaign_name": _campaign_label(brief),
            "company": company,
            "recipients": "marketing-team@example.com",
            "compliance_findings": compliance_findings or [],
        }
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Comms artifacts (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        channel_name = result.get("channel_name", "")
        subject = (result.get("email_draft") or {}).get("subject", "")
        return _action_result(
            self.system,
            f"Comms artifacts ready: {channel_name}",
            f"Slack {channel_name} + email draft \"{subject[:80]}\".",
            channel_name.lstrip("#") or "comms",
            result,
        )


# ---------------------------------------------------------------------------
# Slack (split out of CommsAgent — see EmailAgent for the email half)
# ---------------------------------------------------------------------------

class SlackAgent:
    """Creates the internal Slack coordination channel via the Comms MCP server."""

    name = "Slack Agent"
    system = "Slack"
    mcp_server = "mcp/comms_mcp.py"
    tool_name = "slack_create_channel"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
        company: str = "Northwind Coffee",
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        args = {"campaign_name": _campaign_label(brief)}
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Slack channel (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        channel_name = result.get("channel_name", "")
        channel_url = result.get("channel_url", "")
        cid = result.get("channel_id", "")
        return _action_result(
            self.system,
            f"Slack channel created: {channel_name}",
            f"Channel {channel_name} at {channel_url}",
            cid or channel_name.lstrip("#") or "slack",
            result,
        )


# ---------------------------------------------------------------------------
# Email (split out of CommsAgent — carries the Compliance legal-review section)
# ---------------------------------------------------------------------------

class EmailAgent:
    """Drafts the launch-brief email via the Comms MCP server.

    Receives the Compliance Reviewer's findings so the drafted email body (and
    this agent's preview) carries the "Pre-flight legal review" section.
    """

    name = "Email Agent"
    system = "Email"
    mcp_server = "mcp/comms_mcp.py"
    tool_name = "gmail_draft_email"

    async def run(
        self,
        plan: Dict[str, Any] | None = None,
        brief: Dict[str, Any] | None = None,
        company: str = "Northwind Coffee",
        compliance_findings: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        plan = plan or {}
        brief = brief or {}
        args = {
            "campaign_name": _campaign_label(brief),
            "company": company,
            "recipients": "marketing-team@example.com",
            "compliance_findings": compliance_findings or [],
        }
        result = await call_mcp_tool(self.mcp_server, self.tool_name, args)

        if "_error" in result:
            return _action_result(
                self.system,
                "Launch email (unavailable)",
                f"MCP error: {result['_error'][:120]}",
                "",
                result,
                error=result["_error"],
            )

        subject = result.get("subject", "")
        draft_id = result.get("draft_id", "")
        body = result.get("body", "")

        # Surface the legal-review section in the preview when it exists, so the
        # closed compliance loop is visible directly in the action event.
        marker = "Pre-flight legal review"
        if marker in body:
            legal_block = body[body.index(marker):].strip()
            preview = f"\"{subject[:60]}\" — {legal_block[:240]}"
        else:
            preview = f"Launch brief email \"{subject[:80]}\"."

        return _action_result(
            self.system,
            "Launch brief email drafted",
            preview,
            draft_id,
            result,
        )
