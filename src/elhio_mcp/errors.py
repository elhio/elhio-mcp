"""
Translation from `elhio` exceptions into MCP tool errors.

An agent cannot read a traceback and cannot inspect an exception's attributes. All it
sees is the text of the error, so every message produced here says what went wrong and
what to do next: which environment variable to set, which tool to call instead, whether
retrying is worthwhile at all.

The mapping is exhaustive over the client's public hierarchy and falls back to the
base `ElhioError`, so a new exception type added upstream still produces a sane
message instead of leaking a masked internal error.

Examples:
    ```python
    from elhio import ElhioAuthError
    from elhio_mcp.errors import to_tool_error

    try:
        await client.analyze("photo.jpg")
    except ElhioError as exc:
        raise to_tool_error(exc) from exc
    ```
"""

from __future__ import annotations

from typing import Optional

from elhio import (
    SUPPORTED_MEDIA_TYPES,
    ElhioAPIError,
    ElhioAuthError,
    ElhioConflictError,
    ElhioConnectionError,
    ElhioError,
    ElhioLocalEngineError,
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
from fastmcp.exceptions import ToolError

__all__ = ["MediaAccessError", "configuration_error", "to_tool_error"]


class MediaAccessError(ToolError):
    """
    A media path was rejected before any work was attempted.

    This is a `ToolError`, so the message always reaches the agent even when
    `mask_error_details` is on. It is raised by `elhio_mcp.media` for paths that do not
    exist, are not files, sit outside the configured roots, or are too large.
    """


def _local_engine_hint() -> str:
    """
    The install instruction for the optional on-device engine.

    Returns:
        A sentence naming the extra to install and the engine to use instead.
    """
    return (
        'Install it with: pip install "elhio-mcp[local]". Alternatively call this '
        "tool with engine='api'."
    )


def _supported_types() -> str:
    """
    The accepted media types, ready to interpolate into a message.

    Returns:
        A comma separated list of MIME types the client can handle.
    """
    return ", ".join(sorted(str(item) for item in SUPPORTED_MEDIA_TYPES))


def _request_suffix(exc: ElhioAPIError) -> str:
    """
    A trailing reference to the server request id, when there is one.

    Args:
        exc: The API error carrying the id.

    Returns:
        A parenthesized request id, or an empty string.
    """
    return f" (request id: {exc.request_id})" if exc.request_id else ""


def to_tool_error(exc: ElhioError) -> ToolError:
    """
    Convert a client exception into a `ToolError` an agent can act on.

    Args:
        exc: Any exception from the `elhio` hierarchy.

    Returns:
        A `ToolError` whose message explains the failure and the next step. The
        original exception should still be chained with `raise ... from exc` so the
        traceback survives in the server log.

    Notes:
        Ordering matters. The checks run from the most specific subclass to the most
        general, because `ElhioAuthError` and friends all derive from `ElhioAPIError`.
    """
    if isinstance(exc, LocalEngineNotInstalledError):
        return ToolError(
            f"The on-device engine is not installed. {_local_engine_hint()}"
        )
    if isinstance(exc, ElhioLocalModelError):
        return ToolError(
            f"The on-device model could not be loaded: {exc}. Check "
            "ELHIO_LOCAL_MODEL_PATH, or use engine='api'."
        )
    if isinstance(exc, ElhioMediaDecodeError):
        return ToolError(
            f"The on-device engine could not decode this media: {exc}. The file may be "
            "corrupt or use an unsupported encoding."
        )
    if isinstance(exc, ElhioLocalEngineError):
        return ToolError(f"The on-device engine failed: {exc}.")

    if isinstance(exc, UnsupportedMediaTypeError):
        return ToolError(
            f"Unsupported media type: {exc}. Supported: {_supported_types()}."
        )

    if isinstance(exc, PredictionFailedError):
        return ToolError(
            f"Processing ended as '{exc.status}' for prediction {exc.prediction_id}. "
            "This prediction will not produce a result. Submit the media again to "
            "retry."
        )
    if isinstance(exc, ElhioTimeoutError):
        return ToolError(
            f"Processing did not finish in time for prediction {exc.prediction_id}. It "
            "may still complete: call get_prediction with that id in a little while, "
            "or retry with a larger timeout."
        )

    if isinstance(exc, ElhioAuthError):
        return ToolError(
            "The Elhio API rejected the credentials. Set a valid ELHIO_API_KEY in the "
            f"environment of this MCP server and restart it{_request_suffix(exc)}."
        )
    if isinstance(exc, ElhioPaymentRequiredError):
        return ToolError(
            f"The Elhio account cannot serve this request: {exc}. This means no active "
            "subscription, no remaining tokens, or a plan limit was reached. Use "
            "estimate_tokens to check what a call would use"
            f"{_request_suffix(exc)}."
        )
    if isinstance(exc, ElhioRateLimitError):
        wait = (
            f" Retry after about {exc.retry_after:.0f} seconds."
            if exc.retry_after
            else " Retry shortly."
        )
        return ToolError(f"The Elhio API rate limit was exceeded.{wait}")
    if isinstance(exc, ElhioNotFoundError):
        return ToolError(
            f"No such resource: {exc}. Check the id. Note the API answers 404 for "
            f"resources that exist but belong to another account{_request_suffix(exc)}."
        )
    if isinstance(exc, ElhioConflictError):
        return ToolError(
            f"This action clashes with something that already exists: {exc}. It was "
            "most likely already done."
        )
    if isinstance(exc, ElhioValidationError):
        fields = "; ".join(str(item) for item in exc.errors) or str(exc)
        return ToolError(f"The Elhio API rejected the request: {fields}.")
    if isinstance(exc, ElhioServerError):
        return ToolError(
            f"The Elhio API is having trouble: {exc}. This is transient, retrying in a "
            f"moment is reasonable{_request_suffix(exc)}."
        )
    if isinstance(exc, ElhioUploadError):
        return ToolError(
            f"Uploading the media failed: {exc}. The upload link may have expired; "
            "submit the media again."
        )
    if isinstance(exc, ElhioConnectionError):
        return ToolError(
            f"The Elhio API could not be reached: {exc}. Check network access and "
            "ELHIO_BASE_URL."
        )
    if isinstance(exc, ElhioAPIError):
        return ToolError(
            f"The Elhio API returned an error: {exc}{_request_suffix(exc)}."
        )

    return ToolError(str(exc) or "The Elhio client reported an unspecified failure.")


def configuration_error(reason: Optional[str] = None) -> ToolError:
    """
    The error raised when the server has no usable Elhio client.

    Args:
        reason: The message from the failure that prevented the client being built.

    Returns:
        A `ToolError` naming the environment variables that need setting.
    """
    detail = f" ({reason})" if reason else ""
    return ToolError(
        f"This server has no usable Elhio client{detail}. Set ELHIO_API_KEY (and "
        "usually ELHIO_SPACE_ID) in the server environment and restart it, or set "
        "ELHIO_ENGINE=local to run on-device without an API key. Read the "
        "elhio://config resource to see what the server resolved."
    )
