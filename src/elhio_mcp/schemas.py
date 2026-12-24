"""
The shapes tools return to an agent.

These mirror the client's own models. Field names, nesting and types are the ones
`elhio` uses, and each score and overlay is the client's model itself, so anything
documented there reads the same here. What they drop is plumbing an agent cannot act
on: presigned upload data, runner and predictor ids, who owns the prediction.

A score carries Elhio's verdict on one detection target in `label`, beside the number
it rests on. What to do with the media is left to the person the agent works for.

Examples:
    ```python
    from elhio_mcp.schemas import AnalysisResult

    result = AnalysisResult.from_detection(detection)
    print(result.max_score, [score.label for score in result.scores])
    ```
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Dict, List, Optional
from uuid import UUID

from elhio import (
    DetectionResult,
    Engine,
    MediaType,
    PredictionDetail,
    PredictionOverlay,
    PredictionScore,
    PredictionStatus,
)
from pydantic import AfterValidator, BaseModel, Field

__all__ = ["AnalysisResult", "ListPage", "PredictionSummary"]


def _as_utc(value: datetime) -> datetime:
    """
    Mark a timestamp without an offset as UTC.

    Args:
        value: A timestamp as the API returned it.

    Returns:
        The same moment with an explicit UTC offset. The API sends UTC without one,
        which is not valid RFC 3339 and fails a client that checks the output
        schema's `date-time` format.
    """
    return value if value.tzinfo else value.replace(tzinfo=UTC)


#: A timestamp that always serializes with its UTC offset.
UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class AnalysisResult(BaseModel):
    """
    What Elhio found in one piece of media.

    Attributes:
        engine: Which engine produced the result.
        prediction_id: The prediction Elhio created, for follow-up calls. Always `null`
            for the on-device engine, which creates no prediction.
        max_score: The highest score across all targets, or 0 when there are none.
        scores: One entry per detection target that ran, with Elhio's verdict on it in
            `label`, such as `Strong Signs of AI Generation` or
            `No Signs of Violent Content`. The on-device engine words its verdicts
            differently, uses other target ids, and also fills in `detected` and
            `matches`.
        picture_url: A signed link to the result's picture, which is the heatmap of what
            Elhio noticed. It is `null` for the on-device engine, while the heatmap is
            still being drawn, and once the prediction's files are gone.
        overlays: The overlays Elhio made with the prediction, heatmap first. Empty for
            the on-device engine.
        media_url: A signed link to the stored media. It is `null` for the on-device
            engine and for a prediction whose media is not kept.
        media_expires_at: When Elhio deletes the prediction's files, for one whose
            media is not kept.
    """

    engine: Engine
    prediction_id: Optional[UUID] = None
    max_score: int = 0
    scores: List[PredictionScore] = Field(default_factory=list)
    picture_url: Optional[str] = None
    overlays: List[PredictionOverlay] = Field(default_factory=list)
    media_url: Optional[str] = None
    media_expires_at: Optional[UtcDatetime] = None

    @classmethod
    def from_detection(cls, detection: DetectionResult) -> AnalysisResult:
        """
        Reshape a client `DetectionResult` for an agent.

        Args:
            detection: The result of a completed analysis.

        Returns:
            The same result with its computed values written out. `max_score` and
            `picture_url` are the client's own properties, not a recomputation.
        """
        return cls.model_validate(detection, from_attributes=True)


class PredictionSummary(BaseModel):
    """
    A stored prediction with what Elhio found, trimmed for an agent.

    Attributes:
        id: The prediction id.
        status: One of `pending_upload`, `processing`, `completed`, `failed`,
            `canceled`.
        created_at: When the prediction was created.
        media_type: The MIME type that was analyzed.
        space_id: The space that processed it, or `null` for a lab's prediction.
        space_name: The name of that space.
        lab_id: The lab that processed it, or `null` for a space's prediction.
        lab_name: The name of that lab.
        payed_tokens: Tokens actually charged, once the API reported them.
        scores: One entry per detection target, with Elhio's verdict on it in `label`.
            Empty until processing completed.
        picture_url: A signed link to the result's picture, which is the heatmap of what
            Elhio noticed. It is `null` until the heatmap is drawn and once the
            prediction's files are gone.
        overlays: The overlays Elhio made with the prediction, heatmap first.
        media_url: A signed link to the stored media, or `null` for a prediction whose
            media is not kept and once the files are gone.
        media_expires_at: When Elhio deletes the prediction's files, for one whose
            media is not kept.
    """

    id: UUID
    status: PredictionStatus
    created_at: Optional[UtcDatetime] = None
    media_type: Optional[MediaType] = None
    space_id: Optional[UUID] = None
    space_name: Optional[str] = None
    lab_id: Optional[UUID] = None
    lab_name: Optional[str] = None
    payed_tokens: Optional[int] = None
    scores: List[PredictionScore] = Field(default_factory=list)
    picture_url: Optional[str] = None
    overlays: List[PredictionOverlay] = Field(default_factory=list)
    media_url: Optional[str] = None
    media_expires_at: Optional[UtcDatetime] = None

    @classmethod
    def from_detail(cls, detail: PredictionDetail) -> PredictionSummary:
        """
        Summarize a stored prediction, including its scores when it has them.

        Args:
            detail: The prediction as the API returned it.

        Returns:
            The prediction without its owner, runner and predictor. `scores` and
            `overlays` are empty while it is still processing, or when it failed
            before producing any.
        """
        return cls.model_validate(detail, from_attributes=True)


class ListPage(BaseModel):
    """
    One page of a listing.

    Attributes:
        items: The records on this page, already trimmed.
        count: How many records match the filters in total.
        has_more: Whether another page exists.
        next_skip: The `skip` value that fetches the next page, when there is one.
    """

    items: List[Dict[str, Any]] = Field(default_factory=list)
    count: int = 0
    has_more: bool = False
    next_skip: Optional[int] = None
