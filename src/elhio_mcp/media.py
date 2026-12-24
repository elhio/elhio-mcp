"""
Path handling for media an agent asks this server to moderate.

Tools accept a filesystem path and nothing else. No URLs, because fetching one turns the
server into a request forwarder that an agent can point at internal addresses. No inline
base64, because a video does not belong in a model's context window.

That leaves one thing to get right: an agent must not be able to talk this server into
reading arbitrary files. Every path passes through `resolve_media_path`, which resolves
symlinks first and then checks containment against the configured roots, so
`../../.ssh/id_rsa` and a symlink pointing there both fail the same check. `load_media`
then reads the vetted file through a single handle, so the bytes that were checked are
the bytes that are sent.

Examples:
    ```python
    from elhio_mcp.media import load_media

    name, data = load_media("photo.jpg")
    print(name, len(data))
    ```
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Optional, Sequence, Tuple

from elhio import ElhioError, MediaInfo, UnsupportedMediaTypeError, probe_media

from .errors import MediaAccessError
from .settings import ElhioMCPSettings, get_settings

__all__ = ["describe_media", "load_media", "resolve_media_path"]


def _format_size(num_bytes: int) -> str:
    """
    Render a byte count the way a person would say it.

    Args:
        num_bytes: The size to render.

    Returns:
        A short string such as `4.2 MB`.
    """
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _refused(raw_path: str, roots: Sequence[Path]) -> MediaAccessError:
    """
    The one answer for every path outside the configured roots.

    Args:
        raw_path: The path as the agent wrote it.
        roots: The directories media may be read from.

    Returns:
        An error that names the path as it was written, never where it leads, so the
        answer says nothing about what exists outside the roots.
    """
    allowed = ", ".join(str(root) for root in roots)
    return MediaAccessError(
        f"Reading {raw_path} is not allowed. This server only accepts media under: "
        f"{allowed}. Move the file there, or set ELHIO_MCP_MEDIA_ROOTS in the server "
        "environment."
    )


def resolve_media_path(
    raw_path: str, *, settings: Optional[ElhioMCPSettings] = None
) -> Path:
    """
    Turn a caller-supplied path into a vetted absolute path.

    Args:
        raw_path: The path as the agent wrote it. `~` is expanded and relative paths are
            taken against the server's working directory.
        settings: Overrides the process settings. Mainly for tests.

    Returns:
        The resolved path, guaranteed to exist, to be a regular file, and to sit inside
        an allowed root.

    Raises:
        MediaAccessError: The path is empty, missing, not a regular file, or outside
            the configured roots.

    Notes:
        A path is judged twice. First by its text alone, before the filesystem is
        touched: a path written outside every root gets the same refusal whether or
        not anything exists there, and is never opened, which matters for a path on a
        network share. Then again once symlinks are resolved, because a path written
        inside a root can still lead out of it.
    """
    settings = settings or get_settings()

    if not raw_path or not raw_path.strip():
        raise MediaAccessError("No media path was given.")

    roots = settings.resolved_media_roots()
    if not settings.allow_any_path:
        if any(root == Path(root.anchor) for root in roots):
            raise MediaAccessError(
                "The filesystem root is not accepted as a media directory. Set "
                "ELHIO_MCP_MEDIA_ROOTS in the server environment to the directories "
                "media may be read from."
            )
        try:
            written = Path(os.path.abspath(Path(raw_path).expanduser()))
        except (RuntimeError, ValueError):
            raise _refused(raw_path, roots) from None
        spellings = (*roots, *settings.absolute_media_roots())
        if not any(written.is_relative_to(root) for root in spellings):
            raise _refused(raw_path, roots)

    try:
        resolved = Path(raw_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise MediaAccessError(
            f"No such file: {raw_path}. Give an absolute path to a media file on the "
            "machine running this server."
        ) from exc

    if not settings.allow_any_path and not any(
        resolved.is_relative_to(root) for root in roots
    ):
        raise _refused(raw_path, roots)
    if resolved.is_dir():
        raise MediaAccessError(
            f"{resolved} is a directory. Give the path of a single media file."
        )
    if not resolved.is_file():
        raise MediaAccessError(f"{resolved} is not a regular file.")

    return resolved


def _read(path: Path, limit: int) -> bytes:
    """
    Read a vetted file through one handle, refusing it if it changed underneath.

    Args:
        path: A path already vetted by `resolve_media_path`.
        limit: The largest size accepted, in bytes.

    Returns:
        The file's content.

    Raises:
        MediaAccessError: The file is empty, larger than `limit`, unreadable, or no
            longer the file that was vetted.

    Notes:
        Vetting a path and then opening it by name leaves a gap in which the file can
        be swapped for a link to another one. So the file is opened once without
        following a link, the open handle is compared with what the path names now,
        and the content is read from that handle. The size comes from the handle too,
        before anything is read, and the read itself stops just past the limit.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            unchanged = (
                stat.S_ISREG(opened.st_mode)
                and path.resolve(strict=True) == path
                and os.path.samestat(opened, os.stat(path))
            )
            size = opened.st_size
            if unchanged and 0 < size <= limit:
                data = handle.read(limit + 1)
                unchanged = len(data) <= limit
    except OSError as exc:
        raise MediaAccessError(
            f"{path.name} cannot be read by this server: {exc.strerror}."
        ) from exc

    if not unchanged:
        raise MediaAccessError(
            f"{path.name} changed while it was being read. Submit it again."
        )
    if size == 0:
        raise MediaAccessError(f"{path} is empty.")
    if size > limit:
        raise MediaAccessError(
            f"{path} is {_format_size(size)}, over this server's limit of "
            f"{_format_size(limit)}. Raise ELHIO_MCP_MAX_MEDIA_BYTES or submit a "
            "smaller file."
        )
    return data


def describe_media(data: bytes, filename: str) -> MediaInfo:
    """
    Read the media type and dimensions without decoding the media.

    Args:
        data: The content of a file read by `load_media`.
        filename: The file's name, whose extension tells the media type.

    Returns:
        The `MediaInfo` the client's header probe produced.

    Raises:
        MediaAccessError: The file is not a media type the Elhio API accepts, or its
            header cannot be parsed. Failing here saves an upload that the API would
            reject anyway.
    """
    try:
        return probe_media(data, filename=filename)
    except UnsupportedMediaTypeError as exc:
        raise MediaAccessError(
            f"{filename} is not a supported media type: {exc}."
        ) from exc
    except ElhioError as exc:
        raise MediaAccessError(
            f"{filename} could not be read as media. Its header is malformed or cut "
            "short, so the file is most likely corrupt."
        ) from exc


def load_media(
    raw_path: str, *, settings: Optional[ElhioMCPSettings] = None
) -> Tuple[str, bytes]:
    """
    Vet a caller-supplied path and read the media it names.

    Args:
        raw_path: The path as the agent wrote it.
        settings: Overrides the process settings. Mainly for tests.

    Returns:
        The file's name and its content, ready to hand to the client. The content is
        within `ELHIO_MCP_MAX_MEDIA_BYTES` and its header names a supported media type.

    Raises:
        MediaAccessError: The path was refused, or the file is empty, too large,
            unreadable, changed while it was read, or not supported media.

    Notes:
        This blocks on the filesystem, so a tool runs it in a worker thread.
    """
    settings = settings or get_settings()
    path = resolve_media_path(raw_path, settings=settings)
    data = _read(path, settings.max_media_bytes)
    describe_media(data, path.name)
    return path.name, data
