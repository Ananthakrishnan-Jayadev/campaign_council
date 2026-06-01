"""LLM call helper for agents.

Supports Ollama (default) and Anthropic via the `model_for(role)` string.
- "ollama/<model>" -> Ollama /api/chat with format=json
- "claude-*"       -> Anthropic Messages API

All calls return a parsed dict (best-effort JSON). On any failure the caller
gets a structured error dict instead of an exception, so one bad agent does
not bring down a parallel swarm.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

import httpx

from engine.config import OLLAMA_BASE_URL, ANTHROPIC_API_KEY


class LLMError(Exception):
    """Raised internally; the public call returns a dict, not an exception."""


async def call_llm_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float = 300.0,
    max_tokens: int = 1024,
) -> Dict[str, Any]:
    """Call an LLM and return the parsed JSON object it produces.

    Returns a dict shaped like the agent's output_schema on success, or
    {"_error": "..."} on any failure (network, parse, auth, etc.). Callers
    should treat the latter as a malformed-agent signal and fall back.
    """
    try:
        if model.startswith("ollama/"):
            return await _call_ollama_json(
                model.removeprefix("ollama/"),
                system_prompt,
                user_prompt,
                timeout=timeout,
            )
        if model.startswith("claude-") or model.startswith("anthropic/"):
            return await _call_anthropic_json(
                model.removeprefix("anthropic/"),
                system_prompt,
                user_prompt,
                timeout=timeout,
                max_tokens=max_tokens,
            )
        return {"_error": f"unsupported model: {model}"}
    except Exception as e:  # noqa: BLE001 — explicit isolation per agent
        return {"_error": f"{type(e).__name__}: {e}"}


async def _call_ollama_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
) -> Dict[str, Any]:
    """Call Ollama /api/chat with format=json."""
    payload = {
        "model": model,
        "format": "json",
        "stream": False,
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()

    content = (data.get("message") or {}).get("content", "")
    if not content:
        return {"_error": "ollama returned empty content"}

    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        return {"_error": f"json parse failed: {e}", "_raw": content[:500]}


async def _call_anthropic_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
    max_tokens: int,
) -> Dict[str, Any]:
    """Call Anthropic Messages API and parse the first text block as JSON."""
    if not ANTHROPIC_API_KEY:
        return {"_error": "ANTHROPIC_API_KEY not set"}

    headers = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt + "\n\nRespond with ONLY a JSON object matching the requested schema. No prose, no code fences.",
        "messages": [{"role": "user", "content": user_prompt}],
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            "https://api.anthropic.com/v1/messages",
            json=body,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()

    text = ""
    for block in data.get("content", []):
        if block.get("type") == "text":
            text = block.get("text", "")
            break
    if not text:
        return {"_error": "anthropic returned no text block"}

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        return {"_error": f"json parse failed: {e}", "_raw": text[:500]}
