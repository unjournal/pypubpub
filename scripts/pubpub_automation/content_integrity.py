"""Content-integrity checks for Unjournal evaluation publication.

The checks in this module deliberately test preservation, not quality.  They
make it difficult for an import workflow to silently replace an evaluator's
writing with a shorter or reworded version.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable, Optional


class ContentIntegrityError(ValueError):
    """Raised when a publication does not preserve its declared source."""


@dataclass(frozen=True)
class ContentSource:
    """Declared evaluator-authored source used to create one published pub."""

    identifier: str
    source_path: Optional[str]
    source_sha256: str
    rendered_sha256: str
    character_count: int
    word_count: int
    conversion: str
    rendered_text: str

    def manifest_entry(self) -> dict[str, Any]:
        entry = asdict(self)
        entry.pop("rendered_text")
        return entry


class _VisibleTextParser(HTMLParser):
    """Extract visible text and link targets without third-party packages."""

    _BREAK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in self._BREAK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            for key, value in attrs:
                if key == "href" and value:
                    self.links.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BREAK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _sha256(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _word_count(value: str) -> int:
    return len(re.findall(r"\b\w+\b", value))


def make_content_source(
    rendered_text: str,
    *,
    identifier: str,
    source_path: Path | None = None,
    source_bytes: bytes | None = None,
    conversion: str = "none",
) -> ContentSource:
    """Record the source and text that must survive publication."""
    if not rendered_text or not rendered_text.strip():
        raise ContentIntegrityError(f"{identifier}: evaluation source is empty")

    if source_bytes is None:
        source_bytes = rendered_text.encode("utf-8")

    return ContentSource(
        identifier=identifier,
        source_path=str(source_path) if source_path else None,
        source_sha256=_sha256(source_bytes),
        rendered_sha256=_sha256(rendered_text),
        character_count=len(rendered_text),
        word_count=_word_count(rendered_text),
        conversion=conversion,
        rendered_text=rendered_text,
    )


def _markdown_to_visible_text(value: str) -> str:
    """Normalise only syntax that an importer intentionally renders away."""
    value = html.unescape(value).replace("\r\n", "\n")
    value = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", value)
    return re.sub(r"\s+", " ", value).strip()


def _plain_to_visible_text(value: str) -> str:
    value = html.unescape(value).replace("\r\n", "\n")
    value = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", value)
    return re.sub(r"\s+", " ", value).strip()


def extract_html_text_and_links(html_content: str) -> tuple[str, list[str]]:
    parser = _VisibleTextParser()
    parser.feed(html_content)
    parser.close()
    return "".join(parser.parts), parser.links


def render_source_text_as_html(source_text: str) -> str:
    """Escape source text into paragraphs without interpreting or omitting it."""
    escaped_text = html.escape(source_text)
    paragraphs = escaped_text.split("\n\n")
    return "\n".join(
        f'<p>{paragraph.replace(chr(10), "<br/>")}</p>'
        for paragraph in paragraphs
    )


def extract_prosemirror_text(document: Any) -> str:
    """Extract text in document order from PubPub's ProseMirror response."""
    parts: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("type") == "text" and isinstance(value.get("text"), str):
                parts.append(value["text"])
            for child in value.get("content", []) or []:
                visit(child)
            if value.get("type") in {"paragraph", "heading", "list_item", "table_cell", "table_header"}:
                parts.append("\n")
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(document)
    return "".join(parts)


def assert_source_in_text(source: ContentSource, published_text: str, *, context: str) -> None:
    """Require the complete source text to occur in the published text."""
    expected = _markdown_to_visible_text(source.rendered_text)
    actual = _plain_to_visible_text(published_text)
    if expected not in actual:
        raise ContentIntegrityError(
            f"{context}: published text does not contain the complete declared source "
            f"({source.identifier}; {source.word_count} source words; "
            f"sha256 {source.rendered_sha256[:12]})."
        )


def assert_sourced_excerpt(source: ContentSource, excerpt: str, *, context: str) -> None:
    """Require summary/claim prose to be an exact excerpt of the source."""
    if not excerpt or not excerpt.strip():
        return
    expected = _markdown_to_visible_text(excerpt)
    source_text = _markdown_to_visible_text(source.rendered_text)
    if expected not in source_text:
        raise ContentIntegrityError(
            f"{context}: prose is not an exact excerpt of the declared source "
            f"({source.identifier})."
        )


def assert_source_in_html(source: ContentSource, html_content: str, *, context: str) -> None:
    """Validate source text before an HTML import."""
    visible_text, _ = extract_html_text_and_links(html_content)
    assert_source_in_text(source, visible_text, context=context)


def write_manifest(
    output_dir: Path,
    sources: Iterable[ContentSource],
    *,
    package_title: str,
) -> Path:
    """Write a durable, non-sensitive source-preservation manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": "Evaluator-authored text is imported verbatim; generated framing and ratings are separate.",
        "package_title": package_title,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sources": [source.manifest_entry() for source in sources],
    }
    manifest_path = output_dir / "content_integrity_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as file:
        json.dump(manifest, file, indent=2, ensure_ascii=True)
        file.write("\n")
    return manifest_path
