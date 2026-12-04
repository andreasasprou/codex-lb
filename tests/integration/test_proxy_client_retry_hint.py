"""Surfaced capacity and rate-limit failures tell Codex CLI when to retry.

Codex CLI retries ``server_is_overloaded`` / ``policy_capacity_unavailable``
and a non-quota HTTP 429 inside the turn only when the failure carries a retry
delay: the ``Retry-After`` header of an HTTP error, or ``error.headers`` of a
streamed ``response.failed`` / ``error`` event. Without one the turn fails at
once, even though a retry seconds later usually succeeds.
"""

from __future__ import annotations

import json

import pytest

import app.modules.proxy.service as proxy_module
from app.core.clients.proxy import ProxyResponseError
from app.core.errors import OpenAIErrorDetail
from tests.integration.test_proxy_transient_retry import (
    _extract_events,
    _import_account,
    _record_burst_backoff_sleeps,
    _sse_event,
)

pytestmark = pytest.mark.integration

_NATIVE_CODEX_HEADERS = {"originator": "codex_cli_rs"}
_PAYLOAD = {"model": "gpt-5.1", "instructions": "hi", "input": [], "stream": True}
_OVERLOADED_MESSAGE = "Our servers are currently overloaded. Please try again later."


def _install_terminal_upstream_event(monkeypatch, event: dict) -> None:
    async def fake_stream(payload, headers, access_token, account_id, base_url=None, raise_for_status=False):
        yield _sse_event(event)

    monkeypatch.setattr(proxy_module, "core_stream_responses", fake_stream)


def _install_always_rejecting_upstream(
    monkeypatch, status: int, error: OpenAIErrorDetail, **kwargs
) -> list[str | None]:
    _record_burst_backoff_sleeps(monkeypatch)
    seen_account_ids: list[str | None] = []

    async def fake_stream(payload, headers, access_token, account_id, base_url=None, raise_for_status=False):
        seen_account_ids.append(account_id)
        raise ProxyResponseError(status, {"error": error}, failure_phase="status", **kwargs)
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(proxy_module, "core_stream_responses", fake_stream)
    return seen_account_ids


async def _stream_events(async_client) -> list[dict]:
    async with async_client.stream(
        "POST", "/backend-api/codex/responses", json=_PAYLOAD, headers=_NATIVE_CODEX_HEADERS
    ) as resp:
        assert resp.status_code == 200
        lines = [line async for line in resp.aiter_lines() if line]
    return _extract_events(lines)


@pytest.mark.asyncio
@pytest.mark.parametrize("error_code", ["server_is_overloaded", "policy_capacity_unavailable"])
async def test_streamed_capacity_failure_carries_retry_after(async_client, monkeypatch, error_code):
    await _import_account(async_client, f"acc_hint_{error_code}", f"hint-{error_code}@example.com")
    _install_terminal_upstream_event(
        monkeypatch,
        {
            "type": "response.failed",
            "response": {"id": "resp_hint", "error": {"code": error_code, "message": _OVERLOADED_MESSAGE}},
        },
    )

    events = await _stream_events(async_client)

    failed = [event for event in events if event.get("type") == "response.failed"]
    assert len(failed) == 1
    assert failed[0]["response"]["error"] == {
        "code": error_code,
        "message": _OVERLOADED_MESSAGE,
        "headers": {"retry-after": "5"},
    }


@pytest.mark.asyncio
async def test_streamed_capacity_error_event_carries_retry_after(async_client, monkeypatch):
    await _import_account(async_client, "acc_hint_error_event", "hint-error-event@example.com")
    _install_terminal_upstream_event(
        monkeypatch,
        {
            "type": "error",
            "error": {
                "type": "service_unavailable_error",
                "code": "server_is_overloaded",
                "message": _OVERLOADED_MESSAGE,
            },
        },
    )

    events = await _stream_events(async_client)

    errors = [event for event in events if event.get("type") == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["headers"] == {"retry-after": "5"}


@pytest.mark.asyncio
async def test_streamed_capacity_failure_keeps_upstream_retry_after(async_client, monkeypatch):
    await _import_account(async_client, "acc_hint_upstream", "hint-upstream@example.com")
    _install_terminal_upstream_event(
        monkeypatch,
        {
            "type": "response.failed",
            "response": {
                "id": "resp_hint_upstream",
                "error": {
                    "code": "server_is_overloaded",
                    "message": _OVERLOADED_MESSAGE,
                    "headers": {"Retry-After": "2", "x-request-id": "req_upstream"},
                },
            },
        },
    )

    events = await _stream_events(async_client)

    failed = [event for event in events if event.get("type") == "response.failed"]
    assert failed[0]["response"]["error"]["headers"] == {"Retry-After": "2", "x-request-id": "req_upstream"}


@pytest.mark.asyncio
async def test_streamed_non_capacity_failure_is_unchanged(async_client, monkeypatch):
    await _import_account(async_client, "acc_hint_server_error", "hint-server-error@example.com")
    error = {"code": "server_error", "message": "An error occurred while processing your request."}
    _install_terminal_upstream_event(
        monkeypatch,
        {"type": "response.failed", "response": {"id": "resp_hint_server_error", "error": error}},
    )

    events = await _stream_events(async_client)

    failed = [event for event in events if event.get("type") == "response.failed"]
    assert failed[0]["response"]["error"] == error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"),
    [
        (503, {"code": "server_is_overloaded", "message": _OVERLOADED_MESSAGE}),
        (429, {"code": "rate_limit_exceeded", "message": "Rate limit exceeded"}),
        (429, {"message": "Selected model is at capacity. Please try a different model."}),
    ],
)
async def test_surfaced_http_capacity_rejection_carries_retry_after(async_client, monkeypatch, status, error):
    await _import_account(async_client, "acc_hint_http_a", "hint-http-a@example.com")
    await _import_account(async_client, "acc_hint_http_b", "hint-http-b@example.com")
    seen_account_ids = _install_always_rejecting_upstream(monkeypatch, status, error)

    async with async_client.stream(
        "POST", "/backend-api/codex/responses", json=_PAYLOAD, headers=_NATIVE_CODEX_HEADERS
    ) as resp:
        body = json.loads(await resp.aread())
        assert resp.status_code == status
        assert resp.headers["Retry-After"] == "5"

    assert body == {"error": error}
    assert seen_account_ids


@pytest.mark.asyncio
async def test_surfaced_http_capacity_rejection_keeps_upstream_retry_after(async_client, monkeypatch):
    await _import_account(async_client, "acc_hint_http_upstream", "hint-http-upstream@example.com")
    _install_always_rejecting_upstream(
        monkeypatch,
        503,
        {"code": "server_is_overloaded", "message": _OVERLOADED_MESSAGE},
        retry_after_seconds=2,
        retry_after_header="2",
    )

    async with async_client.stream(
        "POST", "/backend-api/codex/responses", json=_PAYLOAD, headers=_NATIVE_CODEX_HEADERS
    ) as resp:
        await resp.aread()
        assert resp.status_code == 503
        assert resp.headers["Retry-After"] == "2"


@pytest.mark.asyncio
async def test_surfaced_usage_limit_rejection_gets_no_retry_after(async_client, monkeypatch):
    await _import_account(async_client, "acc_hint_usage_limit", "hint-usage-limit@example.com")
    _install_always_rejecting_upstream(monkeypatch, 429, {"message": "The usage limit has been reached"})

    async with async_client.stream(
        "POST", "/backend-api/codex/responses", json=_PAYLOAD, headers=_NATIVE_CODEX_HEADERS
    ) as resp:
        await resp.aread()
        assert resp.status_code == 429
        assert "Retry-After" not in resp.headers
