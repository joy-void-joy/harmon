"""Download, save, and format Discord attachments for agent consumption."""

import logging
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from harmon.agent.models import AttachmentInfo

logger = logging.getLogger(__name__)


async def save_attachment(
    *,
    filename: str,
    content_type: str | None,
    size: int,
    url: str,
    read_fn: Callable[[], Awaitable[bytes]],
    dest_dir: Path,
) -> AttachmentInfo:
    """Download an attachment and save it to dest_dir.

    Uses a UUID prefix to avoid filename collisions.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)

    safe_name = f"{uuid.uuid4().hex[:8]}_{filename}"
    target = dest_dir / safe_name

    try:
        data = await read_fn()
        target.write_bytes(data)
    except Exception as exc:
        logger.warning("Failed to download %s: %s", filename, exc)
        return AttachmentInfo(
            filename=filename,
            content_type=content_type,
            size=size,
            path="",
            url=url,
            error=f"Download failed: {exc}",
        )

    return AttachmentInfo(
        filename=filename,
        content_type=content_type,
        size=size,
        path=str(target),
        url=url,
    )


def _format_size(size: int) -> str:
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    if size >= 1_000:
        return f"{size / 1_000:.1f} KB"
    return f"{size} B"


def format_attachments_for_prompt(attachments: list[AttachmentInfo]) -> str:
    """Format attachment metadata for prepending to a user message."""
    if not attachments:
        return ""

    lines: list[str] = ["[Attachments]"]
    for att in attachments:
        meta = f"{att.filename} ({att.content_type or 'unknown'}, {_format_size(att.size)})"
        if att.error:
            lines.append(f"  {meta} — {att.error}")
        else:
            lines.append(f"  {meta} → {att.path}")
    return "\n".join(lines)
