"""Shared parent-completion sentinel contract for gating and reporting.

The benchmark protocol asks the parent to emit `BENCH_PARENT_DONE` on its own
line. Only that standalone line in visible assistant text declares completion:
prose mentions, inline code, fenced examples, blockquotes, thinking blocks, and
tool content never do. Settle gating and reporting read completion through here
so they can never disagree.
"""

from __future__ import annotations

import re
from typing import Any

PARENT_DONE_SENTINEL = "BENCH_PARENT_DONE"

_FENCE_MARKS = ("```", "~~~")
_INLINE_CODE_RE = re.compile(r"`+[^`\n]*`+")


def visible_prose(text: Any) -> str:
    """Return visible prose lines, dropping fenced code, blockquotes, inline code."""
    fence = ""
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if fence:
            if line.startswith(fence):
                fence = ""
        elif line.startswith(_FENCE_MARKS):
            fence = line[:3]
        elif line.startswith(">"):
            continue
        else:
            lines.append(_INLINE_CODE_RE.sub("", raw_line))
    return "\n".join(lines)


def completion_declared_in_text(text: Any) -> bool:
    """True when visible prose carries the sentinel as a standalone line."""
    return any(line.strip() == PARENT_DONE_SENTINEL for line in visible_prose(text).splitlines())


def assistant_text(message: Any) -> str:
    """Concatenate assistant text blocks; thinking and tool content are excluded."""
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text") or "")
            if text:
                parts.append(text)
    return "\n".join(parts)


def visible_assistant_text(message: Any) -> str:
    """Visible assistant prose, excluding thinking, code examples and quotations."""
    return visible_prose(assistant_text(message))


def completion_declared(message: Any) -> bool:
    """True when an assistant message declares completion with the sentinel line."""
    return completion_declared_in_text(assistant_text(message))
