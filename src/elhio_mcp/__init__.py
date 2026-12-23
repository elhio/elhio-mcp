"""
An MCP server that lets AI agents check images and videos with Elhio.

Elhio spots AI-generated, violent, and explicit media. The server wraps
`elhio`, exposing its moderation lifecycle as MCP tools. The slow part, waiting for
Elhio's API to finish an analysis, runs as a background task, so an agent is never
blocked on a poll loop.

Quick start:
    ```python
    from elhio_mcp import create_server

    mcp = create_server()
    mcp.run()
    ```
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from .settings import ElhioMCPSettings

__all__ = ["__version__", "create_server"]

try:
    __version__ = version("elhio-mcp")
except PackageNotFoundError:  # pragma: running from an uninstalled checkout
    __version__ = "0.0.0+unknown"


def create_server(settings: Optional[ElhioMCPSettings] = None) -> FastMCP:
    """
    Build a fully wired server instance.

    Args:
        settings: Overrides the process settings. Mainly used for testing.

    Returns:
        The `FastMCP` server, with every tool, resource, and middleware attached.

    Note:
        The import is deferred so that reading `elhio_mcp.__version__` does not drag in
        FastMCP and the Elhio client.
    """
    from .server import create_server as _create_server

    return _create_server(settings)
