"""
Serialization helpers shared by the tool modules.

Two jobs: turn the client's pydantic models into plain JSON-ready dictionaries without
their empty fields, and turn its `Page` objects into a page shape that tells an agent
whether to ask for more.

Examples:
    ```python
    from elhio_mcp.utils import to_page

    page = await client.spaces.list(limit=20)
    return to_page(page, skip=0)
    ```
"""

from __future__ import annotations

from typing import Any, Dict

from elhio import MAX_LIMIT
from pydantic import BaseModel

from .schemas import ListPage

__all__ = ["clamp_limit", "to_dict", "to_page"]


def to_dict(model: BaseModel) -> Dict[str, Any]:
    """
    Render a model as a JSON-ready dictionary without its empty fields.

    Args:
        model: Any pydantic model from the client.

    Returns:
        The model's fields with `None` values removed. UUIDs and datetimes come out as
        strings, so the result is safe to return straight from a tool.
    """
    return model.model_dump(mode="json", exclude_none=True)


def to_page(page: Any, *, skip: int) -> ListPage:
    """
    Convert a client `Page` into the listing shape tools return.

    Args:
        page: A `Page` of any record type.
        skip: The offset that produced this page, used to compute the next one.

    Returns:
        A `ListPage` carrying the trimmed records and the offset for the next page.
        `next_skip` is `None` on the last page, which is how an agent knows to stop.

    Notes:
        `Page` implements `__iter__` over its items, so `dict(page)` and
        `list(page)` mean different things. This uses the item list explicitly.

        The client's own `Page.has_more` is deliberately not used. It compares the size
        of one page against the total, which only answers the question for the first
        page; past `skip=0` it stays True on the last page and an agent paging to the
        end never stops. Comparing `skip + len(items)` against the total is what the
        client's own documentation tells callers to do instead.
    """
    items = [to_dict(item) for item in page.data]
    seen = skip + len(items)
    has_more = seen < page.count
    return ListPage(
        items=items,
        count=page.count,
        has_more=has_more,
        next_skip=seen if has_more else None,
    )


def clamp_limit(limit: int) -> int:
    """
    Keep a caller-supplied page size inside what the API accepts.

    Args:
        limit: The requested page size.

    Returns:
        A page size between 1 and the API maximum of 100.
    """
    return max(1, min(limit, MAX_LIMIT))
