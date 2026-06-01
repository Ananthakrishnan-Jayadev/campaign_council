"""Serper API search client for research agents."""

import os
import sys
from typing import List, Dict, Any

import httpx

# Allow running this file directly (python engine/tools/serper.py): put the
# project root on sys.path so the `engine` package is importable.
if __package__ in (None, ""):
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engine.config import SERPER_API_KEY


async def serper_search(query: str, num: int = 8) -> List[Dict[str, str]]:
    """Search Google via Serper API and return results.

    Args:
        query: Search query string
        num: Number of results to return (max 10)

    Returns:
        List of search results with title, link, and snippet
    """
    if not SERPER_API_KEY:
        # Return empty results if no API key - will use fallback
        return []

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://google.serper.dev/search",
            json={"q": query, "num": num},
            headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

        results = []
        for item in data.get("organic", [])[:num]:
            results.append({
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            })
        return results


if __name__ == "__main__":
    import asyncio

    async def main():
        results = await serper_search("cold brew concentrate demographics", num=5)
        for r in results:
            print(f"Title: {r['title']}")
            print(f"Link: {r['link']}")
            print(f"Snippet: {r['snippet']}")
            print()

    asyncio.run(main())
