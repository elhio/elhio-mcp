"""
The shared `AsyncElhioClient` every tool talks to.

One client is built for the life of the server, plus one for the background task
worker, and injected into tools with FastMCP's `Shared` dependency. This allows a
single `httpx` connection pool to be reused across calls instead of initiating a new
TLS handshake per tool invocation.

Building it can fail: `AsyncElhioClient` raises when the API engine is selected and no
API key resolves. That failure is captured rather than raised, because a server that
refuses to start reads as "the MCP server is broken" in a desktop client, with nothing
to say why. Instead, every tool call reports the real problem and names the variable to
set, and the `elhio://config` resource shows what the server resolved.

Examples:
    ```python
    from fastmcp.dependencies import Shared
    from elhio_mcp.client import ElhioClientHandle, elhio_client


    @mcp.tool
    async def my_tool(
        handle: ElhioClientHandle = Shared(elhio_client),
    ) -> str:
        client = handle.require()
        return client.base_url
    ```
"""

from __future__ import annotations

import importlib.util
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Optional

from elhio import AsyncElhioClient, ElhioError, Engine, EnvSource

from .errors import configuration_error
from .settings import env_file

__all__ = ["ElhioClientHandle", "elhio_client"]

logger = logging.getLogger("elhio_mcp")


class ElhioClientHandle:
    """
    A built client, or the reason there isn't one.

    Attributes:
        client: The `AsyncElhioClient`, or `None` if construction failed.
        error: The `ElhioError` that prevented construction, or `None`.
    """

    def __init__(
        self,
        client: Optional[AsyncElhioClient] = None,
        error: Optional[ElhioError] = None,
    ) -> None:
        """
        Store whichever of the two outcomes occurred.

        Args:
            client: The client, when construction succeeded.
            error: The construction failure, when it did not.
        """
        self.client = client
        self.error = error

    def require(self) -> AsyncElhioClient:
        """
        The client, or an error explaining how to configure the server.

        Returns:
            The `AsyncElhioClient` for this server.

        Raises:
            ToolError: No client could be built. The message names the environment
                variables that need setting.
        """
        if self.client is None:
            raise configuration_error(str(self.error) if self.error else None)
        return self.client

    def describe(self) -> Dict[str, Any]:
        """
        A redacted view of the resolved configuration, safe to hand to an agent.

        Returns:
            The engine, base URL, default space, and readiness of the server. The API
            key is reported only as a boolean, never echoed.

        Notes:
            The space and the key are resolved the way the client resolved them, from
            the environment and then the env file named by `ELHIO_ENV_FILE`. A client
            for the on-device engine is built without a key, so its existence does not
            show that one is set.
        """
        if self.client is None:
            return {
                "ready": False,
                "error": str(self.error) if self.error else "unknown",
                "api_key_present": False,
            }
        env = EnvSource(env_file())
        return {
            "ready": True,
            "engine": self.client.engine.value,
            "base_url": self.client.base_url,
            "space_id": env.get_optional("ELHIO_SPACE_ID"),
            "api_key_present": bool(env.get_optional("ELHIO_API_KEY")),
            "local_engine_available": _local_engine_available(),
        }


def _local_engine_available() -> bool:
    """
    Whether the optional on-device engine is installed.

    Returns:
        True when `elhio_local` can be found. It is looked up rather than imported,
        because importing it loads an ONNX runtime, and every agent that reads
        `elhio://config` asks this question.
    """
    return importlib.util.find_spec("elhio_local") is not None


@asynccontextmanager
async def elhio_client() -> AsyncIterator[ElhioClientHandle]:
    """
    Build the shared client for the life of the server.

    Yields:
        An `ElhioClientHandle` wrapping the client, or the error that prevented it.

    Notes:
        This is the factory passed to FastMCP's `Shared`, which caches it by function
        identity. Every tool that declares `Shared(elhio_client)` therefore receives
        the same handle, and the client is closed once when the server shuts down.

        A background task runs in the task worker, which resolves `Shared` on its own
        and so holds a second client.
    """
    try:
        client = AsyncElhioClient(env_file=env_file())
    except ElhioError as exc:
        logger.warning("Elhio client unavailable: %s", exc)
        yield ElhioClientHandle(error=exc)
        return

    handle = ElhioClientHandle(client=client)
    engine = client.engine
    logger.info(
        "Elhio client ready (engine=%s, base_url=%s)",
        engine.value,
        client.base_url if engine is Engine.API else "-",
    )
    try:
        yield handle
    finally:
        await client.aclose()
