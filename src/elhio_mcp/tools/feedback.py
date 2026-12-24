"""
Reporting on a result and handing it to someone else.

Feedback closes the loop when a human disagrees with a score, which is the signal
Elhio learns from. A share turns one result into a link that can be opened without
an API key, so a moderator can look at the media themselves.

Both act on a specific `(prediction_id, target_id)` pair, because a single prediction
carries one result per detection target and the two operations are only meaningful about
one of them at a time. The prediction id comes from `analyze_media` or
`get_prediction`, and the target id from `target.id` of an entry in their `scores`.

Examples:
    ```python
    await submit_feedback(
        prediction_id,
        target_id,
        is_positive=False,
        description="clearly a painting, not a photo",
    )
    ```
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from elhio import ElhioError
from fastmcp import FastMCP
from fastmcp.dependencies import Shared

from ..client import ElhioClientHandle, elhio_client
from ..errors import to_tool_error
from ..utils import to_dict

__all__ = ["register"]


def register(mcp: FastMCP) -> None:
    """
    Attach the feedback and sharing tools to a server.

    Args:
        mcp: The server to register on.
    """

    @mcp.tool(annotations={"readOnlyHint": False, "openWorldHint": True})
    async def submit_feedback(
        prediction_id: str,
        target_id: str,
        is_positive: bool,
        description: Optional[str] = None,
        handle: ElhioClientHandle = Shared(elhio_client),
    ) -> Dict[str, Any]:
        """
        Tell Elhio whether one detection result was right.

        Args:
            prediction_id: The prediction the result belongs to.
            target_id: Which detection target's result is being judged. Take it from
                `target.id` of the entry in `scores` being judged.
            is_positive: True when the result was correct, False when it was wrong.
            description: Up to 255 characters explaining the judgment. Say what the
                media actually shows, not what the score should have been.

        Returns:
            The stored reaction.

        Notes:
            Only one reaction may exist per prediction and target. Submitting a second
            one reports a conflict rather than replacing the first.

            Elhio keeps the media of a prediction it receives feedback on, even in a
            space that otherwise deletes media after processing.
        """
        client = handle.require()
        try:
            reaction = await client.reactions.create(
                prediction_id=prediction_id,
                target_id=target_id,
                is_positive=is_positive,
                description=description,
            )
        except ElhioError as exc:
            raise to_tool_error(exc) from exc
        return to_dict(reaction)

    @mcp.tool(annotations={"readOnlyHint": False, "openWorldHint": True})
    async def share_result(
        prediction_id: str,
        target_id: str,
        expires_in: Optional[int] = None,
        handle: ElhioClientHandle = Shared(elhio_client),
    ) -> Dict[str, Any]:
        """
        Create a link to one detection result that anyone can open.

        Args:
            prediction_id: The prediction to share.
            target_id: Which detection target's result to show. Take it from
                `target.id` of an entry in `scores`.
            expires_in: Days until the link stops working, from 1 to 7. Defaults to
                Elhio's own default.

        Returns:
            The share, including the URL to hand to a person and when it expires.

        Note:
            The link shows the analyzed media to whoever holds it. Do not post one
            somewhere public without checking that is intended.

            Only one link may exist per prediction, whichever target it shows, and it
            cannot be revoked before it expires. Keep the URL: asking again reports a
            conflict rather than returning the link.
        """
        client = handle.require()
        try:
            share = await client.shares.create(
                prediction_id=prediction_id, target_id=target_id, expires_in=expires_in
            )
        except ElhioError as exc:
            raise to_tool_error(exc) from exc
        return to_dict(share)
