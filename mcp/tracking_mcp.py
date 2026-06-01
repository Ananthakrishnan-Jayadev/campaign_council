"""Tracking MCP server (stdio).

Exposes `tracking_configure` — provisions UTM scheme, pixel events, and a
BI registration record. Fully mocked.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List

from fastmcp import FastMCP


app = FastMCP("tracking-mcp")


def _bi_id(seed: str) -> str:
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]
    return f"bi_reg_{h}"


@app.tool()
def tracking_configure(
    campaign_name: str,
    channels: List[str],
    objective: str = "back_to_school",
) -> Dict[str, Any]:
    """Configure tracking for an approved campaign.

    Args:
        campaign_name: Campaign label, used as the utm_campaign value.
        channels: List of channel names that will run (Meta, Walmart, etc.).
        objective: Marketing objective slug.

    Returns:
        Dict with `utm_scheme`, `pixel_config`, `bi_registration_id`.
    """
    slug = "".join(c.lower() if c.isalnum() else "_" for c in campaign_name).strip("_")
    utm_scheme = (
        f"utm_source={{channel}}&utm_medium=cpc&utm_campaign={slug}&"
        f"utm_content={{creative_id}}"
    )
    pixel_config = {
        "events": ["PageView", "ViewContent", "AddToCart", "InitiateCheckout", "Purchase"],
        "version": "2.0",
        "advanced_matching": True,
        "deduplication_key": "event_id",
    }
    return {
        "utm_scheme": utm_scheme,
        "pixel_config": pixel_config,
        "bi_registration_id": _bi_id(f"{campaign_name}|{','.join(channels)}|{objective}"),
        "channels": channels,
        "status": "CONFIGURED",
    }


if __name__ == "__main__":
    app.run()
