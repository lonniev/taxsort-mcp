"""One LLM generation through the fleet's model router.

Which provider, which model, and which headers to send are
``tollbooth.llm_route``'s decision. This module loads the operator's
``llm_api_key``, posts the Messages-API envelope, and turns a refusal into
a patron-safe error. The key never appears in a log line.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from tollbooth.llm_route import (
    TIER_WRITER,
    build_messages_request,
    error_message,
    llm_failure_situation,
    resolve_route,
)

logger = logging.getLogger(__name__)

_TIMEOUT = 90.0


async def load_llm_api_key() -> str | None:
    """The operator's vaulted model-router key, or None when it is missing."""
    from server import runtime

    try:
        creds = await runtime.load_credentials(["llm_api_key"])
        key = creds.get("llm_api_key")
        return key.strip() if isinstance(key, str) and key.strip() else None
    except Exception:  # noqa: BLE001
        return None


def frontend_route(api_key: str) -> dict[str, str]:
    """What the browser needs to call the same router: key, base URL, model.

    The backend talks to the Anthropic-compatible ``…/v1/messages`` endpoint.
    The frontend uses OpenRouter's OpenAI-compatible ``…/v1/chat/completions``,
    so ``base_url`` is the ``…/v1`` prefix both share.
    """
    route = resolve_route(api_key=api_key, tier=TIER_WRITER)
    endpoint = route.endpoint.rstrip("/")
    if endpoint.endswith("/messages"):
        base_url = endpoint[: -len("/messages")]
    else:
        base_url = endpoint
    return {"key": api_key, "base_url": base_url, "model": route.model}


def _text_of(data: dict[str, Any]) -> str:
    """Join the text blocks of a Messages-API response."""
    blocks = data.get("content") or []
    return "".join(
        str(b.get("text") or "")
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    ).strip()


async def complete(
    *,
    api_key: str,
    system: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    timeout_s: float = _TIMEOUT,
) -> dict[str, Any]:
    """One generation. Returns ``{"text": ...}`` or ``{"error": ...}``.

    ``messages`` is the conversation so far, including the latest user turn.
    History is TaxSort's, not the wheel's: ``build_messages_request`` only
    knows a single user string, so this fills the envelope and then replaces
    ``messages`` with the multi-turn list.
    """
    route = resolve_route(api_key=api_key, tier=TIER_WRITER)
    last_user = ""
    for turn in reversed(messages):
        if turn.get("role") == "user":
            last_user = str(turn.get("content") or "")
            break
    req = build_messages_request(
        route,
        system=system,
        user=last_user or " ",
        max_tokens=max_tokens,
        timeout_seconds=timeout_s,
        timeout_max_seconds=timeout_s,
    )
    req["json"]["messages"] = [
        {"role": m.get("role") or "user", "content": str(m.get("content") or "")}
        for m in messages
    ]

    try:
        async with httpx.AsyncClient(timeout=req["timeout"]) as client:
            resp = await client.post(req["url"], headers=req["headers"], json=req["json"])
    except httpx.HTTPError as exc:
        logger.warning("LLM transport failed: %s", type(exc).__name__)
        return {"error": "The AI provider couldn't complete this request."}

    if resp.status_code >= 400:
        try:
            body: object = resp.json()
        except ValueError:
            body = resp.text
        situation = llm_failure_situation(status=resp.status_code, body=body)
        logger.warning(
            "LLM refused: HTTP %s %s (%s)",
            resp.status_code,
            situation.error_code,
            error_message(body)[:200],
        )
        return {"error": situation.message, "error_code": situation.error_code}

    try:
        data = resp.json()
    except ValueError:
        return {"error": "The AI provider answered with something unreadable."}
    if not isinstance(data, dict):
        return {"error": "The AI provider answered with something unreadable."}

    text = _text_of(data)
    if not text:
        return {"error": "The AI returned an empty answer."}
    return {"text": text, "model": str(data.get("model") or route.model)}
