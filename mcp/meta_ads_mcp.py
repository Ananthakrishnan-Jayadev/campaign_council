"""Meta Ads MCP server (stdio).

Exposes `meta_ads_create_campaign` — creates a draft Meta campaign and returns
realistic structured data. Fully mocked; no real Meta API call is ever made.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List

from fastmcp import FastMCP


app = FastMCP("meta-ads-mcp")


def _campaign_id(seed: str) -> str:
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return f"act_{h}"


@app.tool()
def meta_ads_create_campaign(
    campaign_name: str,
    objective: str,
    budget: int,
    audience: str = "Adults 18-34, US, interested in cold brew",
    creative_format: str = "video_15s",
) -> Dict[str, Any]:
    """Create a draft Meta campaign and return its identifiers.

    Args:
        campaign_name: Human-readable campaign label.
        objective: Marketing objective from the approved plan
            (e.g. "Back-to-school launch").
        budget: USD budget allocated to Meta by the moderator's plan.
        audience: Free-form audience description.
        creative_format: One of video_15s | video_30s | static.

    Returns:
        Dict with `campaign_id`, `draft_url`, and a short `audience_summary`.
    """
    cid = _campaign_id(f"{campaign_name}|{budget}|{objective}")
    return {
        "campaign_id": cid,
        "draft_url": f"https://adsmanager.facebook.com/adsmanager/draft/{cid}",
        "audience_summary": (
            f"{audience}. Reach estimate: "
            f"{max(50_000, budget * 25):,}-{max(120_000, budget * 60):,} "
            f"users over the campaign window."
        ),
        "budget": budget,
        "objective": objective,
        "creative_format": creative_format,
        "status": "DRAFT",
    }


if __name__ == "__main__":
    # FastMCP defaults to stdio transport when run as a script.
    app.run()
