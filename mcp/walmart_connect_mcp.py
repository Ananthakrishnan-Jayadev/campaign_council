"""Walmart Connect MCP server (stdio).

Exposes `walmart_connect_create_campaign` — creates a draft Walmart Connect
campaign and returns realistic placement + creative spec data.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List

from fastmcp import FastMCP


app = FastMCP("walmart-connect-mcp")


def _campaign_id(seed: str) -> str:
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return f"wc_{h}"


@app.tool()
def walmart_connect_create_campaign(
    campaign_name: str,
    objective: str,
    budget: int,
    sku: str = "northwind-cold-brew-12pk",
    duration_weeks: int = 6,
) -> Dict[str, Any]:
    """Create a draft Walmart Connect campaign.

    Args:
        campaign_name: Human-readable label.
        objective: Marketing objective.
        budget: USD budget allocated to Walmart Connect.
        sku: Product SKU to promote.
        duration_weeks: Flight length in weeks.

    Returns:
        Dict with `campaign_id`, `placements`, `creative_specs`.
    """
    cid = _campaign_id(f"{campaign_name}|{sku}|{budget}")

    # Placement mix biases toward Search + Sponsored Product for retail intent.
    placements: List[Dict[str, Any]] = [
        {"surface": "Search Results", "share": 0.45, "format": "sponsored_product"},
        {"surface": "Item Page",      "share": 0.25, "format": "sponsored_product"},
        {"surface": "Home Page",      "share": 0.20, "format": "sponsored_brand"},
        {"surface": "Category Page",  "share": 0.10, "format": "sponsored_brand"},
    ]
    creative_specs = {
        "headline_max_chars": 75,
        "video": {"duration_sec": 15, "aspect": "16:9", "captions": True},
        "static": {"dimensions": "1200x628", "format": "JPEG/PNG"},
        "lifestyle_image_required": True,
    }
    return {
        "campaign_id": cid,
        "placements": placements,
        "creative_specs": creative_specs,
        "budget": budget,
        "sku": sku,
        "duration_weeks": duration_weeks,
        "status": "DRAFT",
    }


if __name__ == "__main__":
    app.run()
