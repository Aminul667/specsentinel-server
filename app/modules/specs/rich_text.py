"""Rich-text cell values: a Tiptap (ProseMirror) document, stored as a JSON string.

Only the formatting the editor offers is allowed: paragraphs, line breaks, bullet and
numbered lists; bold, italic, underline, code, subscript and superscript. Anything else
is refused, and unknown attributes are dropped, so stored content is always safe to show.
"""

import json
from typing import Any

BLOCKS = {"paragraph", "bulletList", "orderedList", "listItem"}
INLINE = {"text", "hardBreak"}
MARKS = {"bold", "italic", "underline", "code", "subscript", "superscript"}
MAX_DEPTH = 12


def _clean_marks(marks: object) -> list[dict[str, str]]:
    if marks is None:
        return []
    if not isinstance(marks, list):
        raise ValueError("Rich text marks must be a list.")
    cleaned: list[dict[str, str]] = []
    for mark in marks:
        kind = mark.get("type") if isinstance(mark, dict) else None
        if kind not in MARKS:
            raise ValueError(f"Rich text can't use the formatting {kind!r}.")
        cleaned.append({"type": kind})
    return cleaned


def _clean_node(node: object, depth: int) -> dict[str, Any]:
    if depth > MAX_DEPTH or not isinstance(node, dict):
        raise ValueError("Rich text is nested too deeply or malformed.")
    kind = node.get("type")
    if kind == "text":
        text = node.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("Rich text has an empty text part.")
        cleaned: dict[str, Any] = {"type": "text", "text": text}
        if marks := _clean_marks(node.get("marks")):
            cleaned["marks"] = marks
        return cleaned
    if kind == "hardBreak":
        return {"type": "hardBreak"}
    if kind not in BLOCKS:
        raise ValueError(f"Rich text can't contain {kind!r}.")
    cleaned = {"type": kind}
    if kind == "orderedList":
        attrs = node.get("attrs") or {}
        start = attrs.get("start", 1) if isinstance(attrs, dict) else 1
        cleaned["attrs"] = {"start": start if isinstance(start, int) and start > 0 else 1}
    content = node.get("content") or []
    if not isinstance(content, list):
        raise ValueError("Rich text content must be a list.")
    if content:
        cleaned["content"] = [_clean_node(child, depth + 1) for child in content]
    return cleaned


def _parse(value: str) -> dict[str, Any]:
    try:
        doc = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("Rich text isn't a valid document.") from error
    if not isinstance(doc, dict) or doc.get("type") != "doc":
        raise ValueError("Rich text isn't a valid document.")
    return doc


def normalize_rich_text(value: str) -> str:
    """The cleaned document as compact JSON, or "" when it has no text. Raises ValueError."""
    if not value:
        return ""
    doc = _parse(value)
    content = doc.get("content") or []
    if not isinstance(content, list):
        raise ValueError("Rich text content must be a list.")
    cleaned = {"type": "doc", "content": [_clean_node(node, 1) for node in content]}
    if not rich_to_plain(cleaned).strip():
        return ""
    return json.dumps(cleaned, separators=(",", ":"), ensure_ascii=False)


def _plain_lines(node: dict[str, Any], prefix: str = "") -> list[str]:
    kind = node.get("type")
    children: list[dict[str, Any]] = node.get("content") or []
    if kind == "paragraph":
        text = "".join(
            child.get("text", "") if child.get("type") == "text" else "\n" for child in children
        )
        return [prefix + line for line in text.split("\n")] if text else [prefix.rstrip()]
    if kind in ("bulletList", "orderedList"):
        start = int((node.get("attrs") or {}).get("start", 1))
        lines: list[str] = []
        for number, item in enumerate(children, start=start):
            marker = "- " if kind == "bulletList" else f"{number}. "
            lines += _plain_lines(item, prefix + marker)
        return lines
    lines = []
    for index, child in enumerate(children):
        # Only the first line of a list item carries the marker
        lines += _plain_lines(child, prefix if index == 0 else " " * len(prefix))
    return lines


def rich_to_plain(value: str | dict[str, Any]) -> str:
    """The text of a rich document: one line per paragraph, list items with - or 1."""
    doc = _parse(value) if isinstance(value, str) else value
    return "\n".join(_plain_lines(doc)).strip("\n")


def plain_to_rich(text: str) -> str:
    """A document with one paragraph per line of `text` ("" stays "")."""
    if not text.strip():
        return ""
    paragraphs = [
        {"type": "paragraph", "content": [{"type": "text", "text": line}]}
        if line
        else {"type": "paragraph"}
        for line in text.split("\n")
    ]
    return json.dumps(
        {"type": "doc", "content": paragraphs}, separators=(",", ":"), ensure_ascii=False
    )
