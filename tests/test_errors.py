"""
Tests for the client-exception to tool-error translation.

An agent only ever sees the message, so each test asserts on the part of it that tells
the agent what to do next, not on the wording around it.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from elhio import (
    ElhioAPIError,
    ElhioAuthError,
    ElhioConflictError,
    ElhioConnectionError,
    ElhioError,
    ElhioLocalModelError,
    ElhioMediaDecodeError,
    ElhioNotFoundError,
    ElhioPaymentRequiredError,
    ElhioRateLimitError,
    ElhioServerError,
    ElhioTimeoutError,
    ElhioUploadError,
    ElhioValidationError,
    LocalEngineNotInstalledError,
    PredictionFailedError,
    UnsupportedMediaTypeError,
)

from conftest import PREDICTION_ID, SPACES_URL, mock_lifecycle
from elhio_mcp.errors import to_tool_error


@pytest.mark.parametrize(
    ("exception", "expected"),
    [
        (ElhioAuthError("nope", status_code=401), "ELHIO_API_KEY"),
        (ElhioPaymentRequiredError("no plan", status_code=402), "subscription"),
        (ElhioNotFoundError("gone", status_code=404), "Check the id"),
        (ElhioConflictError("exists", status_code=409), "already"),
        (
            ElhioValidationError(
                "x: req", status_code=422, detail=[{"loc": ["body", "x"], "msg": "req"}]
            ),
            "x: req",
        ),
        (ElhioServerError("boom", status_code=503), "transient"),
        (ElhioRateLimitError("slow", status_code=429, retry_after=12), "12 seconds"),
        (ElhioRateLimitError("slow", status_code=429), "Retry shortly"),
        (ElhioConnectionError("unreachable"), "ELHIO_BASE_URL"),
        (ElhioUploadError("expired"), "submit the media again"),
        (ElhioAPIError("teapot", status_code=418), "418"),
        (ElhioTimeoutError("too slow", prediction_id=PREDICTION_ID), "get_prediction"),
        (PredictionFailedError("bad", status="canceled"), "canceled"),
        (LocalEngineNotInstalledError("absent"), "elhio-mcp[local]"),
        (ElhioLocalModelError("no model"), "ELHIO_LOCAL_MODEL_PATH"),
        (ElhioMediaDecodeError("garbage"), "could not decode"),
        (UnsupportedMediaTypeError("application/pdf"), "image/png"),
        (ElhioError("something local"), "something local"),
    ],
)
def test_every_client_error_becomes_an_actionable_message(exception, expected):
    assert expected in str(to_tool_error(exception))


def test_the_request_id_is_quoted_when_the_server_sent_one():
    exception = ElhioAuthError("nope", status_code=401, request_id="req-42")

    assert "req-42" in str(to_tool_error(exception))


def test_a_timeout_says_why_and_warns_against_submitting_again():
    exception = ElhioTimeoutError(
        f"Prediction {PREDICTION_ID} did not complete within 90.0s (last status: "
        "processing, the last check was rate limited)",
        prediction_id=PREDICTION_ID,
    )

    message = str(to_tool_error(exception))

    assert "the last check was rate limited" in message
    assert f"get_prediction with id {PREDICTION_ID}" in message
    assert "second analysis" in message
    assert "retry" not in message.lower()


def test_the_local_engine_hint_names_the_extra_and_the_other_engine():
    message = str(to_tool_error(LocalEngineNotInstalledError("absent")))

    assert "elhio-mcp[local]" in message
    assert "engine='api'" in message


@respx.mock
async def test_an_api_error_reaches_the_agent_through_a_tool(client):
    respx.get(SPACES_URL).mock(
        return_value=httpx.Response(401, json={"detail": "Invalid API key"})
    )

    async with client as session:
        with pytest.raises(Exception, match="ELHIO_API_KEY"):
            await session.call_tool("list_spaces", {})


@respx.mock
async def test_a_timeout_names_the_prediction_to_come_back_to(client, settings, png):
    # a caller's timeout must be more than 2 seconds, so shorten the default
    settings.default_poll_timeout = 0.01
    mock_lifecycle(status="processing")

    async with client as session:
        with pytest.raises(Exception, match=str(PREDICTION_ID)):
            await session.call_tool("analyze_media", {"path": str(png)})


@respx.mock
async def test_a_wait_that_ends_rate_limited_says_so(client, settings, png):
    settings.default_poll_timeout = 0.01
    routes = mock_lifecycle(status="processing")
    routes["status"].return_value = httpx.Response(
        429, json={"detail": "Rate limit exceeded."}
    )

    async with client as session:
        with pytest.raises(Exception, match="rate limited") as raised:
            await session.call_tool("analyze_media", {"path": str(png)})

    assert f"get_prediction with id {PREDICTION_ID}" in str(raised.value)
