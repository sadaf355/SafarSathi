"""Tests exercising the real anthropic 2.x SDK client against MockTransport.

In anthropic 2.18.0, the SDK migrated its transport layer from `httpx` to
`httpx2` and actively rejects plain `httpx.Client` objects via
`_reject_httpx_object`. These tests inject `httpx2.MockTransport` into the
real `anthropic.Anthropic` client (via `anthropic.DefaultHttpxClient`) so the
SDK's own request serialization, header injection, Pydantic `Message` /
`TextBlock` / `ToolUseBlock` parsing, and `APIStatusError` exception parsing
execute end-to-end against realistic Anthropic Messages API HTTP responses.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2
import pytest

from app.config import Settings
from app.services import assistant_service


def _messages_payload(
    *,
    content: list[dict[str, Any]],
    stop_reason: str = "end_turn",
    model: str = "claude-sonnet-5-5",
    msg_id: str = "msg_01TestRealSdk",
) -> dict[str, Any]:
    return {
        "id": msg_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 35},
        "content": content,
    }


def _patch_anthropic_transport(monkeypatch, handler):
    """Wrap anthropic.Anthropic only to attach a MockTransport HTTP client."""
    real_cls = anthropic.Anthropic
    recorded_requests: list[dict[str, Any]] = []

    def _wrapped_handler(request: httpx2.Request) -> httpx2.Response:
        recorded_requests.append(
            {
                "method": request.method,
                "url": str(request.url),
                "headers": {k.lower(): v for k, v in request.headers.items()},
                "body": json.loads(request.content.decode("utf-8")) if request.content else None,
            }
        )
        return handler(request, len(recorded_requests) - 1)

    def _factory(*, api_key=None, **kwargs):
        kwargs.setdefault("max_retries", 0)
        kwargs["http_client"] = anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(_wrapped_handler)
        )
        return real_cls(api_key=api_key, **kwargs)

    monkeypatch.setattr(anthropic, "Anthropic", _factory)
    monkeypatch.setattr(
        assistant_service,
        "get_settings",
        lambda: Settings(_env_file=None, anthropic_api_key="sk-ant-test-real-sdk", anthropic_model="claude-sonnet-5-5"),
    )
    return recorded_requests


def test_real_sdk_messages_parse_text_tool_use_and_errors():
    """Directly verify anthropic 2.18.0 response & error parsing with MockTransport."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content.decode("utf-8"))
        user_msg = payload["messages"][0]["content"]
        if user_msg == "trigger-error":
            return httpx2.Response(
                429,
                json={
                    "type": "error",
                    "error": {"type": "rate_limit_error", "message": "Rate limit exceeded"},
                },
            )
        if len(payload["messages"]) == 1 and user_msg == "trigger-tool":
            return httpx2.Response(
                200,
                json=_messages_payload(
                    stop_reason="tool_use",
                    content=[
                        {
                            "type": "tool_use",
                            "id": "toolu_01ABC",
                            "name": "get_impact",
                            "input": {},
                        }
                    ],
                ),
            )
        return httpx2.Response(
            200,
            json=_messages_payload(
                stop_reason="end_turn",
                content=[{"type": "text", "text": "Parsed cleanly by anthropic 2.x."}],
            ),
        )

    client = anthropic.Anthropic(
        api_key="sk-ant-direct",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )

    # 1. Text response parsed into Message + TextBlock
    text_msg = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=100,
        messages=[{"role": "user", "content": "hello"}],
    )
    assert isinstance(text_msg, anthropic.types.Message)
    assert text_msg.stop_reason == "end_turn"
    assert isinstance(text_msg.content[0], anthropic.types.TextBlock)
    assert text_msg.content[0].text == "Parsed cleanly by anthropic 2.x."

    # 2. Tool-use response parsed into ToolUseBlock & accepted back on follow-up turn
    tool_msg = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=100,
        messages=[{"role": "user", "content": "trigger-tool"}],
    )
    assert tool_msg.stop_reason == "tool_use"
    assert isinstance(tool_msg.content[0], anthropic.types.ToolUseBlock)
    assert tool_msg.content[0].id == "toolu_01ABC"
    assert tool_msg.content[0].name == "get_impact"
    assert tool_msg.content[0].input == {}

    follow_up = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=100,
        messages=[
            {"role": "user", "content": "trigger-tool"},
            {"role": "assistant", "content": tool_msg.content},
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": tool_msg.content[0].id, "content": "{}"}],
            },
        ],
    )
    assert follow_up.content[0].text == "Parsed cleanly by anthropic 2.x."

    # 3. API error response parsed into SDK's RateLimitError
    with pytest.raises(anthropic.RateLimitError) as exc_info:
        client.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=100,
            messages=[{"role": "user", "content": "trigger-error"}],
        )
    assert exc_info.value.status_code == 429


def test_assistant_endpoint_real_sdk_text_and_tool_use_loop(client, monkeypatch):
    """Exercise /api/assistant multi-turn tool_use loop through real anthropic 2.x SDK."""
    client.post("/api/trips/trip-ladakh-2025/disruptions", json={"type": "flight-delay", "delayMinutes": 180})
    options = client.post("/api/trips/trip-ladakh-2025/recovery-options/generate").json()
    target_id = options[0]["id"]

    def handler(request: httpx2.Request, idx: int) -> httpx2.Response:
        if idx == 0:
            return httpx2.Response(
                200,
                json=_messages_payload(
                    msg_id="msg_turn_1",
                    stop_reason="tool_use",
                    content=[
                        {"type": "tool_use", "id": "toolu_impact", "name": "get_impact", "input": {}},
                        {
                            "type": "tool_use",
                            "id": "toolu_propose",
                            "name": "propose_apply_recovery",
                            "input": {"recovery_id": target_id},
                        },
                    ],
                ),
            )
        return httpx2.Response(
            200,
            json=_messages_payload(
                msg_id="msg_turn_2",
                stop_reason="end_turn",
                content=[{"type": "text", "text": f"I recommend option {target_id}; please confirm to apply."}],
            ),
        )

    recorded = _patch_anthropic_transport(monkeypatch, handler)

    resp = client.post(
        "/api/assistant",
        json={"tripId": "trip-ladakh-2025", "message": "Please help fix my disrupted trip"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "llm"
    assert target_id in body["content"]
    assert body["proposedRecoveryId"] == target_id

    assert len(recorded) == 2
    assert recorded[0]["headers"]["authorization"] == "Bearer sk-ant-test-real-sdk"
    assert recorded[0]["headers"]["anthropic-version"] == "2026-10-21"
    assert recorded[0]["url"].endswith("/v1/messages")
    assert [t["name"] for t in recorded[0]["body"]["tools"]] == [
        "get_impact",
        "list_recovery_options",
        "propose_apply_recovery",
    ]
    # Second request contains SDK-serialized assistant tool_use blocks + user tool_result blocks
    turn2_messages = recorded[1]["body"]["messages"]
    assert turn2_messages[1]["role"] == "assistant"
    assert [b["type"] for b in turn2_messages[1]["content"]] == ["tool_use", "tool_use"]
    assert turn2_messages[2]["role"] == "user"
    assert [b["type"] for b in turn2_messages[2]["content"]] == ["tool_result", "tool_result"]


def test_recovery_narrative_and_extract_through_real_sdk(client, monkeypatch):
    """Exercise generate_recovery_narrative and extract_disruption via real SDK & MockTransport."""
    client.post("/api/trips/trip-ladakh-2025/disruptions", json={"type": "flight-delay", "delayMinutes": 180})
    client.post("/api/trips/trip-ladakh-2025/recovery-options/generate")

    def handler(request: httpx2.Request, idx: int) -> httpx2.Response:
        body = json.loads(request.content.decode("utf-8"))
        if "Extract a travel disruption" in body.get("system", ""):
            return httpx2.Response(
                200,
                json=_messages_payload(
                    content=[
                        {
                            "type": "text",
                            "text": '{"type": "hotel-cancellation", "delayMinutes": null, "flightNumber": null}',
                        }
                    ]
                ),
            )
        return httpx2.Response(
            200,
            json=_messages_payload(
                content=[
                    {
                        "type": "text",
                        "text": "The top recovery preserves all bookings with a +₹4,200 fare difference.",
                    }
                ]
            ),
        )

    recorded = _patch_anthropic_transport(monkeypatch, handler)

    narrative_resp = client.post(
        "/api/assistant/recovery-narrative",
        json={"tripId": "trip-ladakh-2025"},
    )
    assert narrative_resp.status_code == 200
    assert narrative_resp.json()["source"] == "llm"
    assert "preserves all bookings" in narrative_resp.json()["narrative"]

    extracted = assistant_service.extract_disruption(None, "Our Leh property was dropped")
    assert extracted.type == "hotel-cancellation"
    assert len(recorded) == 2


def test_all_sdk_paths_fall_back_gracefully_on_api_error_responses(client, monkeypatch):
    """Verify 401/500 API error JSON parsed by real anthropic 2.x triggers safe fallbacks."""
    client.post("/api/trips/trip-ladakh-2025/disruptions", json={"type": "flight-delay", "delayMinutes": 180})
    client.post("/api/trips/trip-ladakh-2025/recovery-options/generate")

    def error_handler(request: httpx2.Request, idx: int) -> httpx2.Response:
        if idx == 0:
            return httpx2.Response(
                401,
                json={"type": "error", "error": {"type": "authentication_error", "message": "Invalid API key"}},
            )
        return httpx2.Response(
            500,
            json={"type": "error", "error": {"type": "api_error", "message": "Internal server error"}},
        )

    recorded = _patch_anthropic_transport(monkeypatch, error_handler)

    assistant_resp = client.post(
        "/api/assistant",
        json={"tripId": "trip-ladakh-2025", "message": "Why is this recommended?"},
    )
    assert assistant_resp.status_code == 200
    assert assistant_resp.json()["source"] == "deterministic"

    narrative_resp = client.post(
        "/api/assistant/recovery-narrative",
        json={"tripId": "trip-ladakh-2025"},
    )
    assert narrative_resp.status_code == 200
    assert narrative_resp.json()["source"] == "deterministic"

    extracted = assistant_service.extract_disruption(None, "my flight was moved")
    assert extracted.type == "flight-delay"
    assert len(recorded) == 3
