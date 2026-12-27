"""
The tools that actually analyze media.

The `analyze_media` tool is the reason this server exists and the only tool declared as
a background task. An API analysis creates a prediction, uploads the bytes, and then
polls until a GPU somewhere has finished with it, which for a video can take a minute
or more. Run synchronously that blocks the agent's turn; run as a task the agent gets
a handle immediately and collects the result when it is ready.

The lifecycle itself is not reimplemented here. `AsyncElhioClient.analyze` already does
create, upload, confirm, poll and fetch, and it is the code path the client's own test
suite covers.

The pace of the polling is the client's too, so no interval is passed. It checks after
a second and then less and less often, up to every five seconds, and waits out a check
that fails, such as one the API's rate limit refuses, instead of failing an analysis
that is still running. The API counts status checks per user, or per organization for
service accounts, so a fixed, fast pace here would use up a limit other integrations
share.

Examples:
    ```python
    result = await analyze_media("/srv/uploads/photo.jpg")
    print(result.max_score, [score.label for score in result.scores])
    ```
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Annotated, Literal, Optional

from elhio import (
    ElhioConnectionError,
    ElhioError,
    ElhioRateLimitError,
    ElhioServerError,
    TokenEstimate,
)
from fastmcp import FastMCP
from fastmcp.dependencies import Progress, Shared
from fastmcp.exceptions import ToolError
from fastmcp.utilities.tasks import TaskConfig
from pydantic import Field

from ..client import ElhioClientHandle, elhio_client
from ..errors import to_tool_error
from ..media import load_media
from ..schemas import AnalysisResult
from ..settings import ElhioMCPSettings, get_settings

__all__ = ["register"]

#: The seconds a caller's `timeout` must exceed, published as the tool schema's
#: exclusive minimum.
_MIN_TIMEOUT = 2.0


def register(mcp: FastMCP, settings: Optional[ElhioMCPSettings] = None) -> None:
    """
    Attach the moderation tools to a server.

    Args:
        mcp: The server to register on.
        settings: Decides whether `analyze_media` is declared as a background task.
            FastMCP refuses to serve a task-declared tool unless the tasks extension
            is registered, so the two decisions have to agree.
    """
    settings = settings or get_settings()
    # the client checks a long analysis only every five seconds, so polling its task
    # more often gains little and spends the global rate limit
    task_config = (
        TaskConfig(mode="optional", poll_interval=timedelta(seconds=5))
        if settings.enable_tasks
        else None
    )

    @mcp.tool(
        task=task_config,
        annotations={"readOnlyHint": False, "openWorldHint": True},
    )
    async def analyze_media(
        path: str,
        space_id: Optional[str] = None,
        engine: Optional[Literal["api", "local"]] = None,
        timeout: Optional[
            Annotated[float, Field(gt=_MIN_TIMEOUT, allow_inf_nan=False)]
        ] = None,
        handle: ElhioClientHandle = Shared(elhio_client),
        progress: Progress = Progress(),
    ) -> AnalysisResult:
        """
        Let Elhio check one image or video for AI-generated, violent, or explicit media.

        Args:
            path: Path to a media file on the machine running this server. Must sit
                inside a directory this server is configured to read.
            space_id: Which space to analyze in. Defaults to the server's configured
                space, which the elhio://config resource names. Use list_spaces to see
                the options.
            engine: `api` for the full model, `local` for the lighter on-device one.
                Defaults to the server's configured engine.
            timeout: Seconds to wait for processing, more than 2. Defaults to the
                server setting. It bounds the processing wait only, so a network that
                stops answering, or a request the API's rate limit refuses, can hold
                the call for longer.

        Returns:
            One score per detection target, each with the target it is for, a score
            from 0 to 100 where higher means more strongly detected, and Elhio's verdict
            in `label`. With them come the highest of those scores, the id of the
            prediction that produced them, and for the `api` engine signed links to
            the heatmap in `picture_url`, to every overlay, and to the stored media.

        Notes:
            This tool can run as a background task, and the calling client decides per
            call. Ask for one and the call returns a task handle immediately, to be
            polled for the `AnalysisResult`; ask for nothing and the result comes back
            directly, which for a video may take a minute or more.

            Target ids differ between engines. The on-device engine derives its ids
            from the target name, so they will not match the ids a space reports.
        """
        client = handle.require()

        await progress.set_total(2)
        await progress.set_message("checking media")
        name, data = await asyncio.to_thread(load_media, path, settings=settings)
        await progress.increment()

        wait_for = min(
            timeout if timeout is not None else settings.default_poll_timeout,
            settings.max_poll_timeout,
        )

        await progress.set_message("analyzing")
        try:
            detection = await client.analyze(
                data,
                filename=name,
                space_id=space_id,
                engine=engine,
                timeout=wait_for,
            )
        except (ElhioRateLimitError, ElhioServerError, ElhioConnectionError) as exc:
            # these can end the call after the prediction was created, or completed
            raise ToolError(
                f"{to_tool_error(exc)} A prediction may already exist for this media: "
                "check list_predictions before submitting it again, which would be "
                "charged a second time."
            ) from exc
        except ElhioError as exc:
            raise to_tool_error(exc) from exc
        await progress.increment()
        return AnalysisResult.from_detection(detection)

    @mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True})
    async def estimate_tokens(
        path: str,
        space_id: Optional[str] = None,
        multiplier: Optional[int] = None,
        handle: ElhioClientHandle = Shared(elhio_client),
    ) -> TokenEstimate:
        """
        Project how many tokens analyzing a file will use.

        Args:
            path: Path to the media file to measure.
            space_id: Whose predictor multiplier to use. Defaults to the server's
                configured space.
            multiplier: Supply the multiplier directly to skip the space lookup and
                make this call entirely offline.

        Returns:
            The projected token total and the breakdown behind it: frames, resolution
            tier, per-frame cost, and multiplier.

        Notes:
            This is an estimate. The API reserves a minimum up front and charges the
            real amount once processing finishes.
        """
        client = handle.require()
        name, data = await asyncio.to_thread(load_media, path, settings=settings)

        try:
            return await client.estimate_tokens(
                data, filename=name, space_id=space_id, multiplier=multiplier
            )
        except ElhioError as exc:
            raise to_tool_error(exc) from exc
