"""
Tests for the times an agent reads in a tool's output and the dates it passes in.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from conftest import (
    PREDICTION_ID,
    PREDICTIONS_URL,
    REACTIONS_URL,
    SHARES_URL,
    SPACE_ID,
    SPACES_URL,
    TARGET_ID,
    confirm_response,
    detail_response,
    mock_lifecycle,
    page_response,
    reaction_response,
    share_response,
    space_detail_response,
    space_response,
)
from elhio_mcp.schemas import AnalysisResult, PredictionSummary

#: One moment as the API answers it, with and without its zone.
ANSWERS = ["2026-10-21T07:00:00Z", "2026-10-21T07:00:00"]

#: What an agent reads for that moment, whichever way the API answered.
READ = "2026-10-21T07:00:00Z"


def _json(answer):
    """Wrap a payload in a successful API response."""
    return httpx.Response(200, json=answer)


@pytest.mark.parametrize("answered", ANSWERS)
@respx.mock
async def test_get_prediction_gives_times_with_their_zone(client, answered):
    """Verify that get_prediction gives a stored prediction's times with their zone."""
    respx.get(f"{PREDICTIONS_URL}/{PREDICTION_ID}").mock(
        return_value=_json(
            detail_response(created_at=answered, media_expires_at=answered)
        )
    )

    async with client as session:
        result = await session.call_tool(
            "get_prediction", {"prediction_id": str(PREDICTION_ID)}
        )

    assert result.structured_content["created_at"] == READ
    assert result.structured_content["media_expires_at"] == READ


@pytest.mark.parametrize("answered", ANSWERS)
@respx.mock
async def test_analyze_media_gives_times_with_their_zone(client, png, answered):
    """Verify that analyze_media gives the media's expiry with its zone."""
    routes = mock_lifecycle()
    routes["detail"].mock(
        return_value=_json(detail_response(media_expires_at=answered))
    )

    async with client as session:
        result = await session.call_tool("analyze_media", {"path": str(png)})

    assert result.structured_content["media_expires_at"] == READ


@pytest.mark.parametrize("answered", ANSWERS)
@respx.mock
async def test_the_lists_give_times_with_their_zone(client, answered):
    """Verify that the listing tools and the spaces resource keep each time's zone."""
    respx.get(PREDICTIONS_URL).mock(
        return_value=_json(page_response([confirm_response(created_at=answered)]))
    )
    respx.get(SPACES_URL).mock(
        return_value=_json(page_response([space_response(created_at=answered)]))
    )

    async with client as session:
        predictions = await session.call_tool("list_predictions", {})
        spaces = await session.call_tool("list_spaces", {})
        resource = await session.read_resource("elhio://spaces")

    assert predictions.structured_content["items"][0]["created_at"] == READ
    assert spaces.structured_content["items"][0]["created_at"] == READ
    assert json.loads(resource[0].text)["spaces"][0]["created_at"] == READ


@pytest.mark.parametrize("answered", ANSWERS)
@respx.mock
async def test_single_records_give_times_with_their_zone(client, answered):
    """Verify that a space, a reaction and a share give times with their zone."""
    respx.get(f"{SPACES_URL}/{SPACE_ID}").mock(
        return_value=_json(space_detail_response(created_at=answered))
    )
    respx.post(REACTIONS_URL).mock(
        return_value=_json(reaction_response(created_at=answered))
    )
    respx.post(SHARES_URL).mock(
        return_value=_json(share_response(created_at=answered, expired_at=answered))
    )
    about = {"prediction_id": str(PREDICTION_ID), "target_id": str(TARGET_ID)}

    async with client as session:
        space = await session.call_tool("get_space", {"space_id": str(SPACE_ID)})
        reaction = await session.call_tool(
            "submit_feedback", {**about, "is_positive": True}
        )
        share = await session.call_tool("share_result", about)

    assert space.structured_content["created_at"] == READ
    assert reaction.structured_content["created_at"] == READ
    assert share.structured_content["created_at"] == READ
    assert share.structured_content["expired_at"] == READ


def test_fraction_digits_are_kept():
    """Verify that a time keeps its fraction of a second, all six digits."""
    summary = PredictionSummary.model_validate(
        {
            "id": str(PREDICTION_ID),
            "status": "completed",
            "created_at": "2026-10-21T07:00:00.123456Z",
        }
    )

    assert summary.model_dump(mode="json")["created_at"] == (
        "2026-10-21T07:00:00.123456Z"
    )


@pytest.mark.parametrize(
    ("shape", "field"),
    [
        (PredictionSummary, "created_at"),
        (PredictionSummary, "media_expires_at"),
        (AnalysisResult, "media_expires_at"),
    ],
)
def test_the_output_schema_names_a_date_time(shape, field):
    """Verify that the output schema declares each time's `date-time` format."""
    forms = shape.model_json_schema()["properties"][field]["anyOf"]

    assert {"type": "string", "format": "date-time"} in forms


@pytest.mark.parametrize(
    "text",
    [
        "2026-10-21",
        "2026-10-21T09:00:00",
        "2026-10-21T09:00:00+02:00",
        "2026-10-21T07:00:00Z",
    ],
)
@respx.mock
async def test_list_predictions_passes_dates_as_written(client, text):
    """Verify that list_predictions sends the agent's dates as written."""
    route = respx.get(PREDICTIONS_URL).mock(return_value=_json(page_response([])))

    async with client as session:
        await session.call_tool(
            "list_predictions", {"start_date": text, "end_date": text}
        )

    sent = route.calls.last.request.url.params
    assert sent["start_date"] == text
    assert sent["end_date"] == text


async def test_the_tool_says_which_zone_a_date_is_in(client):
    """Verify that list_predictions tells the agent how a date's zone is read."""
    async with client as session:
        tools = {tool.name: tool for tool in await session.list_tools()}

    described = json.dumps(tools["list_predictions"].input_schema)
    description = f"{tools['list_predictions'].description} {described}"
    assert "without an offset is UTC" in description
    assert "includes that whole day in UTC" in description
    assert "day after" not in description
