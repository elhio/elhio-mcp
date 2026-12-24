"""
The middleware stack wrapped around every MCP request.

Three concerns, ordered from outside in:

1. Timing and logging, so a slow or failing call leaves a trace. Logs go to stderr,
   which matters because stdout carries the protocol on the stdio transport.
2. Generic error handling, so nothing escapes as an unhandled exception. It exempts
   `ToolError` and rejected arguments, because those messages were written for the
   agent and must arrive as they were phrased rather than as an internal failure.
3. Rate limiting, in two tiers. A global ceiling covers every message; a much tighter
   budget covers the tools that create billable predictions, because an agent in a retry
   loop can otherwise spend real money quickly.

Examples:
    ```python
    from elhio_mcp.middleware import build_middleware

    mcp = FastMCP("elhio", middleware=build_middleware(settings))
    ```
"""

from __future__ import annotations

import logging
from typing import Any, List

from fastmcp.exceptions import ToolError, ValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.server.middleware.error_handling import ErrorHandlingMiddleware
from fastmcp.server.middleware.logging import LoggingMiddleware
from fastmcp.server.middleware.rate_limiting import (
    RateLimitingMiddleware,
    TokenBucketRateLimiter,
)
from fastmcp.server.middleware.timing import TimingMiddleware

from .settings import ElhioMCPSettings

__all__ = [
    "ElhioErrorHandlingMiddleware",
    "PredictionRateLimitMiddleware",
    "build_middleware",
]

logger = logging.getLogger("elhio_mcp")

#: Tools that create a billable prediction, and so deserve their own budget.
BILLABLE_TOOLS = frozenset({"analyze_media"})


class ElhioErrorHandlingMiddleware(ErrorHandlingMiddleware):
    """
    FastMCP's error handler, with deliberate tool errors left intact.

    Notes:
        The stock middleware turns every exception it does not know into a protocol
        error, by default `MCPError(-32603, "Internal error: ...")`. A `ToolError` this
        server raises on purpose and a `ValidationError` for arguments that do not fit
        a tool's schema both describe a mistake the agent can correct, so they pass
        through unchanged and FastMCP reports them as tool results with `isError` set.
        An agent reading "Internal error" has no reason to believe the fault is its
        own.
    """

    def _transform_error(
        self, error: Exception, context: MiddlewareContext
    ) -> Exception:
        """
        Convert an exception to its MCP form, exempting the agent's own mistakes.

        Args:
            error: The exception raised further in.
            context: The message being handled.

        Returns:
            The error unchanged when it is a `ToolError` this server raised
            deliberately or a `ValidationError` for arguments the tool rejected,
            otherwise whatever the stock transformation makes of it.
        """
        if isinstance(error, (ToolError, ValidationError)):
            return error
        return super()._transform_error(error, context)


class PredictionRateLimitMiddleware(Middleware):
    """
    A second, tighter rate limit for the tools that spend tokens.

    Attributes:
        requests_per_minute: How many billable tool calls are allowed per minute.

    Notes:
        The bucket is global to the server rather than per client. The point is to
        protect the Elhio account from a runaway agent, and the account is what every
        caller shares.
    """

    def __init__(self, requests_per_minute: float) -> None:
        """
        Build the token bucket for the billable tools.

        Args:
            requests_per_minute: Sustained rate allowed.
        """
        self.requests_per_minute = requests_per_minute
        self._limiter = TokenBucketRateLimiter(
            capacity=max(1, int(requests_per_minute)),
            refill_rate=requests_per_minute / 60.0,
        )

    async def on_call_tool(
        self, context: MiddlewareContext, call_next: CallNext
    ) -> Any:
        """
        Charge a token before running a billable tool.

        Args:
            context: The call being handled.
            call_next: The rest of the pipeline.

        Returns:
            Whatever the tool returned.

        Raises:
            ToolError: The budget is exhausted. The message says how long to wait,
                because an agent that is told only "slow down" will retry immediately.
        """
        name = getattr(context.message, "name", None)
        if name in BILLABLE_TOOLS and not await self._limiter.consume():
            wait = max(1, round(60.0 / max(self.requests_per_minute, 1e-6)))
            raise ToolError(
                f"This server allows {self.requests_per_minute:g} {name} calls per "
                f"minute and that budget is spent. Wait about {wait} seconds before "
                "trying again."
            )
        return await call_next(context)


def build_middleware(settings: ElhioMCPSettings) -> List[Middleware]:
    """
    Assemble the middleware stack for a server.

    Args:
        settings: The server settings that tune logging and the rate limits.

    Returns:
        The middleware in the order FastMCP should run them, outermost first.
    """
    return [
        TimingMiddleware(logger=logger),
        LoggingMiddleware(
            logger=logger,
            include_payloads=settings.include_payloads_in_logs,
            max_payload_length=settings.max_payload_log_length,
        ),
        ElhioErrorHandlingMiddleware(logger=logger, include_traceback=False),
        RateLimitingMiddleware(
            max_requests_per_second=settings.max_requests_per_second,
            burst_capacity=settings.burst_capacity,
            global_limit=True,
        ),
        PredictionRateLimitMiddleware(
            requests_per_minute=settings.prediction_requests_per_minute
        ),
    ]
