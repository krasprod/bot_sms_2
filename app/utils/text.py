from __future__ import annotations

import re


_INLINE_WHITESPACE_RE = re.compile(r"[^\S\r\n]+")
_BLANK_LINE_RE = re.compile(r"\n{3,}")


def normalize_message_text(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        return ""

    normalized_lines = [
        _INLINE_WHITESPACE_RE.sub(" ", line).strip()
        for line in stripped.splitlines()
    ]
    normalized = "\n".join(normalized_lines)
    normalized = _BLANK_LINE_RE.sub("\n\n", normalized)
    return normalized.strip()
