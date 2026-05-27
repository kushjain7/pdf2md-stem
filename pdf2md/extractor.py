"""
extractor.py — Extract structured text blocks from text-based PDFs using PyMuPDF.

Each page yields a list of TextBlock objects with text, font size, bold flag,
and bounding-box coordinates.  Processing is per-page to keep memory flat.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Generator

import fitz  # PyMuPDF

logger = logging.getLogger("pdf2md.extractor")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class TextSpan:
    """A contiguous run of text with uniform font properties."""
    text: str
    font_size: float
    is_bold: bool
    is_italic: bool
    bbox: tuple  # (x0, y0, x1, y1)


@dataclass
class TextLine:
    """A single line of text on a page, composed of spans."""
    spans: List[TextSpan] = field(default_factory=list)
    bbox: tuple = (0, 0, 0, 0)

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.spans if s.text.strip())


@dataclass
class TextBlock:
    """A rectangular block of text on a page, composed of lines."""
    lines: List[TextLine] = field(default_factory=list)
    bbox: tuple = (0, 0, 0, 0)  # (x0, y0, x1, y1)

    @property
    def text(self) -> str:
        """Full text of the block with lines joined by newlines."""
        return "\n".join(ln.text for ln in self.lines if ln.text.strip())

    @property
    def text_flat(self) -> str:
        """Full text joined with spaces (for single-line comparison)."""
        return " ".join(ln.text for ln in self.lines if ln.text.strip())

    @property
    def all_spans(self) -> List[TextSpan]:
        """Flat list of all spans across all lines."""
        return [s for ln in self.lines for s in ln.spans]

    @property
    def dominant_font_size(self) -> float:
        """Return the most common font size across spans (by character count)."""
        spans = self.all_spans
        if not spans:
            return 0.0
        size_chars: dict[float, int] = {}
        for s in spans:
            size_chars[s.font_size] = size_chars.get(s.font_size, 0) + len(s.text)
        return max(size_chars, key=size_chars.get)

    @property
    def is_bold(self) -> bool:
        """True if the majority of characters are bold."""
        spans = self.all_spans
        if not spans:
            return False
        bold_chars = sum(len(s.text) for s in spans if s.is_bold)
        total_chars = sum(len(s.text) for s in spans)
        return total_chars > 0 and bold_chars > total_chars * 0.5

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.all_spans)


@dataclass
class RawPage:
    """All extracted data from a single PDF page."""
    page_num: int  # 1-indexed
    blocks: List[TextBlock] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0

    @property
    def full_text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks if b.text.strip())

    @property
    def char_count(self) -> int:
        return sum(b.char_count for b in self.blocks)


# ---------------------------------------------------------------------------
# PyMuPDF flag helpers
# ---------------------------------------------------------------------------
# Flags per the PDF spec / PyMuPDF docs:
#   bit 0 (1)  = superscript
#   bit 1 (2)  = italic
#   bit 2 (4)  = serif
#   bit 3 (8)  = monospace
#   bit 4 (16) = bold
_BOLD_FLAG = 1 << 4
_ITALIC_FLAG = 1 << 1


def _is_bold_font(flags: int, font_name: str) -> bool:
    """Detect bold from flags and font name (some fonts encode bold in the name)."""
    if flags & _BOLD_FLAG:
        return True
    fn = font_name.lower()
    return "bold" in fn or "black" in fn or "heavy" in fn


def _is_italic_font(flags: int, font_name: str) -> bool:
    if flags & _ITALIC_FLAG:
        return True
    fn = font_name.lower()
    return "italic" in fn or "oblique" in fn


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _parse_block(block_dict: dict) -> TextBlock | None:
    """Convert a PyMuPDF 'dict'-mode block into a TextBlock.

    PyMuPDF blocks have type 0 (text) or 1 (image).  We skip images.
    """
    if block_dict.get("type", 0) != 0:
        return None

    text_lines: list[TextLine] = []
    for line_dict in block_dict.get("lines", []):
        spans: list[TextSpan] = []
        for span_dict in line_dict.get("spans", []):
            raw_text = span_dict.get("text", "")
            # Preserve internal whitespace within spans but strip leading/trailing
            text = raw_text.strip()
            if not text:
                continue
            flags = span_dict.get("flags", 0)
            font_name = span_dict.get("font", "")
            spans.append(TextSpan(
                text=text,
                font_size=round(span_dict.get("size", 0), 2),
                is_bold=_is_bold_font(flags, font_name),
                is_italic=_is_italic_font(flags, font_name),
                bbox=tuple(span_dict.get("bbox", (0, 0, 0, 0))),
            ))
        if spans:
            text_lines.append(TextLine(
                spans=spans,
                bbox=tuple(line_dict.get("bbox", (0, 0, 0, 0))),
            ))

    if not text_lines:
        return None

    return TextBlock(
        lines=text_lines,
        bbox=tuple(block_dict.get("bbox", (0, 0, 0, 0))),
    )


def extract_page(doc: fitz.Document, page_index: int) -> RawPage:
    """Extract structured text from a single page (0-indexed page_index).

    Returns a RawPage with 1-indexed page_num.
    """
    page = doc.load_page(page_index)
    page_dict = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)

    blocks: list[TextBlock] = []
    for b in page_dict.get("blocks", []):
        tb = _parse_block(b)
        if tb is not None:
            blocks.append(tb)

    # Sort blocks top-to-bottom, then left-to-right (reading order).
    # Quantize Y to 10-pt bands to handle minor vertical jitter.
    blocks.sort(key=lambda blk: (round(blk.bbox[1] / 10) * 10, blk.bbox[0]))

    raw = RawPage(
        page_num=page_index + 1,
        blocks=blocks,
        width=page.rect.width,
        height=page.rect.height,
    )
    logger.debug("Page %d: %d blocks, %d chars",
                 raw.page_num, len(blocks), raw.char_count)
    return raw


def raw_page_from_plain_text(
    page_num: int,
    text: str,
    width: float = 0.0,
    height: float = 0.0,
) -> RawPage:
    """Build a RawPage from plain text (e.g. OCR output). One block, one span, no font metadata."""
    span = TextSpan(
        text=text or "",
        font_size=12.0,
        is_bold=False,
        is_italic=False,
        bbox=(0, 0, 0, 0),
    )
    line = TextLine(spans=[span], bbox=(0, 0, 0, 0))
    block = TextBlock(lines=[line], bbox=(0, 0, 0, 0))
    return RawPage(page_num=page_num, blocks=[block], width=width, height=height)


def iter_pages(
    pdf_path: str,
    *,
    page_indices: list[int] | None = None,
) -> Generator[RawPage, None, None]:
    """Generator that yields one RawPage per page, streaming through the PDF.

    If page_indices is given (0-based), only those pages are yielded.
    If a single page fails, a warning is logged and an empty RawPage is yielded
    so downstream stages can insert a failure marker.
    """
    doc = fitz.open(pdf_path)
    try:
        total = doc.page_count
        indices = page_indices if page_indices is not None else list(range(total))
        logger.info("Opened '%s' — %d pages%s", pdf_path, total, f" (processing {len(indices)} selected)" if page_indices is not None else "")
        for i in indices:
            if i < 0 or i >= total:
                logger.warning("Page index %d out of range [0, %d), skipping", i, total)
                continue
            try:
                yield extract_page(doc, i)
            except Exception as exc:
                logger.warning("Page %d extraction failed: %s", i + 1, exc)
                yield RawPage(page_num=i + 1)
    finally:
        doc.close()
