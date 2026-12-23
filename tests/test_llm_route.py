"""OpenRouter / llm_api_key: credentials, advisor calls, usage, missing key, 402."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import respx
from httpx import Response
from tollbooth.llm_route import DEFAULT_ENDPOINT, DEFAULT_MODEL_WRITER

import server
from tools.advisors import ask_advisor, ask_tax_researcher
from tools.llm import complete, frontend_route, load_llm_api_key
from tools.usage import report_usage


def test_validate_taxsort_creds_requires_llm_api_key():
    errors = server._validate_taxsort_creds({
        "btcpay_host": "https://btcpay.example.com",
        "btcpay_api_key": "k",
        "btcpay_store_id": "s",
    })
    assert any("llm_api_key" in e for e in errors)

    ok = server._validate_taxsort_creds({
        "btcpay_host": "https://btcpay.example.com",
        "btcpay_api_key": "k",
        "btcpay_store_id": "s",
        "llm_api_key": "sk-or-test",
    })
    assert ok == []


def test_operator_template_names_llm_api_key_not_anthropic():
    fields = server.runtime._operator_credential_template.fields
    assert "llm_api_key" in fields
    assert "anthropic_api_key" not in fields
    assert "OpenRouter" in fields["llm_api_key"].description


def test_get_llm_key_keeps_the_frozen_tool_uuid():
    identity = next(ti for ti in server._DOMAIN_TOOLS if ti.capability == "get_llm_key")
    assert identity.tool_id == "a8d55e58-1163-5277-94b7-1384125cec35"
    assert server.get_llm_key._tool_id == identity.tool_id
    assert not hasattr(server, "get_anthropic_key")


def test_frontend_route_strips_messages_suffix_and_uses_writer_model():
    route = frontend_route("sk-or-test")
    assert route["key"] == "sk-or-test"
    assert route["base_url"] == "https://openrouter.ai/api/v1"
    assert route["model"] == DEFAULT_MODEL_WRITER
    assert DEFAULT_ENDPOINT.endswith("/messages")


@pytest.mark.asyncio
async def test_load_llm_api_key_reads_the_renamed_secret():
    with patch("server.runtime.load_credentials", new_callable=AsyncMock) as load:
        load.return_value = {"llm_api_key": "  sk-or-vault  "}
        assert await load_llm_api_key() == "sk-or-vault"
        load.assert_awaited_once_with(["llm_api_key"])


@pytest.mark.asyncio
async def test_load_llm_api_key_missing_or_blank_is_none():
    with patch("server.runtime.load_credentials", new_callable=AsyncMock) as load:
        load.return_value = {"llm_api_key": "  "}
        assert await load_llm_api_key() is None
        load.return_value = {}
        assert await load_llm_api_key() is None


@pytest.mark.asyncio
@respx.mock
async def test_complete_posts_messages_api_to_openrouter():
    route = respx.post("https://openrouter.ai/api/v1/messages").mock(
        return_value=Response(
            200,
            json={
                "model": "x-ai/grok-4.5",
                "content": [{"type": "text", "text": "Hello from the router."}],
            },
        )
    )
    result = await complete(
        api_key="sk-or-test",
        system="You are helpful.",
        messages=[
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello"},
            {"role": "user", "content": "Again"},
        ],
        max_tokens=64,
    )
    assert result["text"] == "Hello from the router."
    assert route.called
    request = route.calls.last.request
    assert request.headers["x-api-key"] == "sk-or-test"
    assert request.headers["anthropic-version"] == "2023-06-01"
    body = request.content
    assert b"x-ai/grok-4.5" in body
    assert b"Again" in body
    assert b"Hello" in body


@pytest.mark.asyncio
@respx.mock
async def test_complete_maps_402_insufficient_credits():
    respx.post("https://openrouter.ai/api/v1/messages").mock(
        return_value=Response(402, json={"error": {"message": "Insufficient credits"}})
    )
    result = await complete(
        api_key="sk-or-test",
        system="sys",
        messages=[{"role": "user", "content": "Hi"}],
        max_tokens=16,
    )
    assert "error" in result
    assert result["error_code"] == "operator_llm_unfunded"


@pytest.mark.asyncio
async def test_ask_advisor_without_key_returns_error():
    with patch("tools.advisors.load_llm_api_key", new_callable=AsyncMock, return_value=None):
        result = await ask_advisor("How do I import?")
    assert result["error"] == "No LLM API key available."


@pytest.mark.asyncio
@respx.mock
async def test_ask_advisor_and_researcher_call_openrouter():
    respx.post("https://openrouter.ai/api/v1/messages").mock(
        return_value=Response(
            200,
            json={"content": [{"type": "text", "text": "Use Import, then Classify."}]},
        )
    )
    with (
        patch("tools.advisors.load_llm_api_key", new_callable=AsyncMock, return_value="sk-or-test"),
        patch("tools.advisors._get_session_context", new_callable=AsyncMock, return_value="No session loaded."),
    ):
        advisor = await ask_advisor("How do I start?")
        researcher = await ask_tax_researcher("What is IRC 162?")
    assert advisor == {"role": "advisor", "text": "Use Import, then Classify."}
    assert researcher == {"role": "researcher", "text": "Use Import, then Classify."}


@pytest.mark.asyncio
async def test_report_usage_accepts_openrouter_model_slugs():
    with patch("tools.usage.execute", new_callable=AsyncMock) as execute:
        result = await report_usage(
            session_id="sess-1",
            npub="npub1test",
            calls=2,
            input_tokens=100,
            output_tokens=40,
            model="x-ai/grok-4.5",
        )
    assert result["recorded"] is True
    assert result["model"] == "x-ai/grok-4.5"
    args = execute.await_args.args
    assert args[-1] == "x-ai/grok-4.5"

    with patch("tools.usage.execute", new_callable=AsyncMock) as execute:
        result = await report_usage(
            session_id="sess-1",
            npub="npub1test",
            calls=1,
            input_tokens=10,
            output_tokens=4,
            model="anthropic/claude-sonnet-4",
        )
    assert result["model"] == "anthropic/claude-sonnet-4"
