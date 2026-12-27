"""
Tests for the tools, driven over the in-memory MCP transport with a mocked API.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from conftest import (
    HEATMAP_URL,
    MEDIA_URL,
    PREDICTION_ID,
    PREDICTIONS_URL,
    PREDICTORS_URL,
    REACTIONS_URL,
    SHARES_URL,
    SPACE_ID,
    SPACES_URL,
    TARGET_ID,
    TARGETS_URL,
    confirm_response,
    detail_response,
    mock_lifecycle,
    page_response,
    predictor_response,
    reaction_response,
    score_entry,
    share_response,
    space_detail_response,
    space_response,
    status_response,
    target_response,
)


@respx.mock
async def test_analyze_media_runs_the_whole_lifecycle(client, png):
    """Verify that analyze_media runs the complete lifecycle of upload and polling."""
    routes = mock_lifecycle()

    async with client as session:
        result = await session.call_tool("analyze_media", {"path": str(png)})

    for name, route in routes.items():
        assert route.called, f"{name} was never called"

    data = result.structured_content
    assert data["engine"] == "api"
    assert data["prediction_id"] == str(PREDICTION_ID)
    assert data["max_score"] == 87
    assert data["scores"][0]["target"]["id"] == str(TARGET_ID)
    assert data["scores"][0]["target"]["name"] == "Deepfake"
    assert data["scores"][0]["score"] == 87


@respx.mock
async def test_the_pace_of_polling_is_the_clients(client, png, waits):
    """
    Verify that analyze_media passes no interval of its own, so the client's schedule
    of a second, then half as long again each time up to five seconds, paces the status
    checks.
    """
    routes = mock_lifecycle()
    routes["status"].side_effect = [
        httpx.Response(200, json=status_response("processing")),
        httpx.Response(200, json=status_response("processing")),
        httpx.Response(200, json=status_response("completed")),
    ]

    async with client as session:
        await session.call_tool("analyze_media", {"path": str(png)})

    assert waits == [1.0, 1.5, 2.25]


@respx.mock
async def test_a_rate_limited_status_check_is_waited_out(client, png, waits):
    """
    Verify that a status check the API's rate limit refuses does not fail the analysis:
    the wait it names is taken and the check made again.
    """
    routes = mock_lifecycle()
    refused = httpx.Response(
        429, headers={"Retry-After": "3"}, json={"detail": "Rate limit exceeded."}
    )
    routes["status"].side_effect = [
        refused,
        refused,
        httpx.Response(200, json=status_response("completed")),
    ]

    async with client as session:
        result = await session.call_tool("analyze_media", {"path": str(png)})

    assert result.structured_content["prediction_id"] == str(PREDICTION_ID)
    assert routes["status"].call_count == 3
    assert waits == [1.0, 3.0, 3.0]


@respx.mock
async def test_the_result_carries_elhios_verdict_and_none_of_its_own(client, png):
    """
    Verify that a score reports the API's label and that the server adds no verdict.
    """
    mock_lifecycle(scores=[score_entry(score=40, label="Authentic")])

    async with client as session:
        result = await session.call_tool("analyze_media", {"path": str(png)})

    data = result.structured_content
    assert set(data) == {
        "engine",
        "prediction_id",
        "max_score",
        "scores",
        "picture_url",
        "overlays",
        "media_url",
        "media_expires_at",
    }
    assert set(data["scores"][0]) == {
        "target",
        "score",
        "label",
        "description",
        "detected",
        "matches",
    }
    assert data["scores"][0]["label"] == "Authentic"
    assert data["scores"][0]["detected"] is None
    assert data["max_score"] == 40


@respx.mock
async def test_the_result_carries_the_heatmap_the_overlays_and_the_media(client, png):
    """Verify that the signed links of an API result reach the agent."""
    mock_lifecycle()

    async with client as session:
        result = await session.call_tool("analyze_media", {"path": str(png)})

    data = result.structured_content
    assert data["picture_url"] == HEATMAP_URL
    assert data["media_url"] == MEDIA_URL
    assert data["media_expires_at"] is None
    overlay = data["overlays"][0]
    assert overlay["overlay"]["code"] == "pred_heatmap"
    assert overlay["status"] == "completed"
    assert overlay["output_url"] == HEATMAP_URL
    assert overlay["drawn"] is True


@respx.mock
async def test_estimate_tokens_reads_the_space_multiplier(client, png):
    """
    Verify that estimate_tokens fetches and applies the space predictor multiplier.
    """
    respx.get(f"{SPACES_URL}/{SPACE_ID}").mock(
        return_value=httpx.Response(200, json=space_detail_response())
    )

    async with client as session:
        result = await session.call_tool("estimate_tokens", {"path": str(png)})

    data = result.structured_content
    assert data["multiplier"] == 3
    assert data["frames"] == 1
    assert data["tokens"] == data["frames"] * data["tier_cost"] * data["multiplier"]


@respx.mock
async def test_estimate_with_an_explicit_multiplier_makes_no_request(client, png):
    """Verify that providing an explicit multiplier skips the space lookup request."""
    route = respx.get(f"{SPACES_URL}/{SPACE_ID}").mock(
        return_value=httpx.Response(200, json=space_detail_response())
    )

    async with client as session:
        await session.call_tool("estimate_tokens", {"path": str(png), "multiplier": 5})

    assert not route.called


@respx.mock
async def test_get_prediction_returns_the_stored_scores(client):
    """Verify that get_prediction returns the status, the scores and the links."""
    respx.get(f"{PREDICTIONS_URL}/{PREDICTION_ID}").mock(
        return_value=httpx.Response(200, json=detail_response())
    )

    async with client as session:
        result = await session.call_tool(
            "get_prediction", {"prediction_id": str(PREDICTION_ID)}
        )

    data = result.structured_content
    assert data["id"] == str(PREDICTION_ID)
    assert data["status"] == "completed"
    assert data["payed_tokens"] == 3
    assert data["scores"][0]["score"] == 87
    assert data["scores"][0]["target"]["id"] == str(TARGET_ID)
    assert data["scores"][0]["label"] == "AI-generated or manipulated"
    assert data["picture_url"] == HEATMAP_URL
    assert data["overlays"][0]["output_url"] == HEATMAP_URL
    assert data["media_url"] == MEDIA_URL


@respx.mock
async def test_get_prediction_names_the_lab_of_a_labs_prediction(client):
    """Verify that a lab's prediction, which has no space, reports its lab."""
    lab_id = "77777777-7777-7777-7777-777777777777"
    respx.get(f"{PREDICTIONS_URL}/{PREDICTION_ID}").mock(
        return_value=httpx.Response(
            200,
            json=detail_response(
                space_id=None, space_name=None, lab_id=lab_id, lab_name="Lab"
            ),
        )
    )

    async with client as session:
        result = await session.call_tool(
            "get_prediction", {"prediction_id": str(PREDICTION_ID)}
        )

    data = result.structured_content
    assert data["space_id"] is None
    assert (data["lab_id"], data["lab_name"]) == (lab_id, "Lab")


@respx.mock
async def test_get_prediction_has_no_scores_while_processing(client):
    """Verify that a prediction still in the processing state returns empty scores."""
    respx.get(f"{PREDICTIONS_URL}/{PREDICTION_ID}").mock(
        return_value=httpx.Response(200, json=detail_response("processing"))
    )

    async with client as session:
        result = await session.call_tool(
            "get_prediction", {"prediction_id": str(PREDICTION_ID)}
        )

    assert result.structured_content["status"] == "processing"
    assert result.structured_content["scores"] == []
    assert result.structured_content["overlays"] == []
    assert result.structured_content["picture_url"] is None


@respx.mock
async def test_list_predictions_reports_the_next_page(client):
    """Verify that list_predictions correctly calculates pagination and next_skip."""
    items = [
        confirm_response(id=f"0000000{n}-0000-0000-0000-000000000000") for n in range(2)
    ]
    respx.get(PREDICTIONS_URL).mock(
        return_value=httpx.Response(200, json=page_response(items, count=10))
    )

    async with client as session:
        result = await session.call_tool("list_predictions", {"limit": 2})

    data = result.structured_content
    assert data["count"] == 10
    assert data["has_more"] is True
    assert data["next_skip"] == 2
    assert len(data["items"]) == 2


@respx.mock
async def test_the_last_page_ends_the_walk(client):
    """
    The final page of a multi-page walk must not advertise another one.

    The client's own `Page.has_more` compares one page against the total, which is only
    right at skip=0. Trusting it here left `has_more` True forever and `next_skip` stuck
    at the same offset, so an agent paging to the end looped.
    """
    items = [
        confirm_response(id=f"0000000{n}-0000-0000-0000-000000000000") for n in range(2)
    ]
    respx.get(PREDICTIONS_URL).mock(
        return_value=httpx.Response(200, json=page_response(items, count=10))
    )

    async with client as session:
        result = await session.call_tool("list_predictions", {"limit": 2, "skip": 8})

    data = result.structured_content
    assert data["count"] == 10
    assert data["has_more"] is False
    assert data["next_skip"] is None


@respx.mock
async def test_a_page_past_the_end_stops(client):
    """An empty page beyond the last record reports no further pages."""
    respx.get(PREDICTIONS_URL).mock(
        return_value=httpx.Response(200, json=page_response([], count=10))
    )

    async with client as session:
        result = await session.call_tool("list_predictions", {"limit": 2, "skip": 10})

    data = result.structured_content
    assert data["items"] == []
    assert data["has_more"] is False
    assert data["next_skip"] is None


@respx.mock
async def test_list_predictions_caps_the_page_size(client):
    """Verify that list_predictions enforces the maximum API page size limit of 100."""
    route = respx.get(PREDICTIONS_URL).mock(
        return_value=httpx.Response(200, json=page_response([]))
    )

    async with client as session:
        await session.call_tool("list_predictions", {"limit": 5000})

    assert route.calls.last.request.url.params["limit"] == "100"


@respx.mock
async def test_list_spaces(client):
    """Verify that list_spaces returns a parsed page of available space records."""
    respx.get(SPACES_URL).mock(
        return_value=httpx.Response(200, json=page_response([space_response()]))
    )

    async with client as session:
        result = await session.call_tool("list_spaces", {})

    assert result.structured_content["items"][0]["name"] == "Test Space"


@respx.mock
async def test_list_spaces_searches_by_name_and_across_organizations(client):
    """Verify that list_spaces passes the search and the organizations switch on."""
    route = respx.get(SPACES_URL).mock(
        return_value=httpx.Response(200, json=page_response([space_response()]))
    )

    async with client as session:
        await session.call_tool(
            "list_spaces", {"search": " test ", "include_organizations": True}
        )

    params = route.calls.last.request.url.params
    assert params["search"] == "test"
    assert params["include_organizations"] == "true"


@respx.mock
async def test_get_space_exposes_targets_and_accepted_media(client):
    """Verify that get_space exposes the enabled targets and the media a space takes."""
    respx.get(f"{SPACES_URL}/{SPACE_ID}").mock(
        return_value=httpx.Response(200, json=space_detail_response())
    )

    async with client as session:
        result = await session.call_tool("get_space", {"space_id": str(SPACE_ID)})

    data = result.structured_content
    assert data["predictor_multiplier"] == 3
    assert data["enabled_targets"][0]["name"] == "Deepfake"
    assert data["enabled_media"] == ["image", "video"]
    assert data["max_media_size"] == 52428800
    assert "target_thresholds" not in data


@respx.mock
async def test_list_targets(client):
    """Verify that list_targets returns the available detection target catalog."""
    respx.get(TARGETS_URL).mock(
        return_value=httpx.Response(200, json=page_response([target_response()]))
    )

    async with client as session:
        result = await session.call_tool("list_targets", {})

    assert result.structured_content["items"][0]["id"] == str(TARGET_ID)


@respx.mock
async def test_list_predictors(client):
    """Verify that list_predictors returns the catalog of available ML predictors."""
    respx.get(PREDICTORS_URL).mock(
        return_value=httpx.Response(200, json=page_response([predictor_response()]))
    )

    async with client as session:
        result = await session.call_tool("list_predictors", {})

    assert result.structured_content["items"][0]["token_multiplier"] == 3


@respx.mock
async def test_submit_feedback(client):
    """Verify that submit_feedback successfully records a user reaction to a result."""
    route = respx.post(REACTIONS_URL).mock(
        return_value=httpx.Response(200, json=reaction_response())
    )

    async with client as session:
        result = await session.call_tool(
            "submit_feedback",
            {
                "prediction_id": str(PREDICTION_ID),
                "target_id": str(TARGET_ID),
                "is_positive": False,
                "description": "a painting, not a photo",
            },
        )

    assert route.called
    assert result.structured_content["prediction_id"] == str(PREDICTION_ID)


@respx.mock
async def test_share_result(client):
    """Verify that share_result successfully generates a public shareable link."""
    respx.post(SHARES_URL).mock(return_value=httpx.Response(200, json=share_response()))

    async with client as session:
        result = await session.call_tool(
            "share_result",
            {"prediction_id": str(PREDICTION_ID), "target_id": str(TARGET_ID)},
        )

    data = result.structured_content
    assert data["share_url"].startswith("https://")
    assert data["picture_url"] == HEATMAP_URL
    assert data["score"]["target"]["name"] == "Deepfake"


@respx.mock
async def test_spaces_resource_lists_every_space(client):
    """
    Verify that the elhio://spaces resource successfully lists all available spaces.
    """
    respx.get(SPACES_URL).mock(
        return_value=httpx.Response(200, json=page_response([space_response()]))
    )

    async with client as session:
        contents = await session.read_resource("elhio://spaces")

    assert "Test Space" in contents[0].text


@respx.mock
async def test_a_failed_prediction_explains_itself(client, png):
    """
    Verify that a failed analysis prediction raises an exception explaining the failure.
    """
    mock_lifecycle(status="failed")

    async with client as session:
        with pytest.raises(Exception, match="failed"):
            await session.call_tool("analyze_media", {"path": str(png)})
