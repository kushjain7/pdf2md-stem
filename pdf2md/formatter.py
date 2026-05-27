"""
formatter.py — Detect headings and assemble final Markdown output.

Uses font-size heuristics from the extractor metadata to promote text blocks
to Markdown headings.  Inserts page markers for provenance.  Applies paragraph
merging at the final stage to produce clean, chunk-friendly Markdown.
"""

from __future__ import annotations

import logging
import re
from typing import List

from pdf2md.cleaner import CleanedPage, merge_broken_lines
from pdf2md.extractor import TextBlock

logger = logging.getLogger("pdf2md.formatter")


# ---------------------------------------------------------------------------
# Font-size statistics
# ---------------------------------------------------------------------------

def _compute_median_font_size(pages: List[CleanedPage]) -> float:
    """Compute the weighted-median font size across all text spans.

    Each character contributes one sample at its span's font size, so the median
    represents the body-text size (which has the most characters).
    """
    size_counts: dict[float, int] = {}
    for page in pages:
        for blk in page.blocks:
            for span in blk.all_spans:
                if span.text.strip():
                    size_counts[span.font_size] = (
                        size_counts.get(span.font_size, 0) + len(span.text)
                    )
    if not size_counts:
        return 12.0

    # Build sorted list and walk to the median
    total = sum(size_counts.values())
    target = total // 2
    cumulative = 0
    for size in sorted(size_counts):
        cumulative += size_counts[size]
        if cumulative >= target:
            return size
    return 12.0


# ---------------------------------------------------------------------------
# Heading detection
# ---------------------------------------------------------------------------

def _classify_block(
    blk: TextBlock,
    median_size: float,
    h1_ratio: float = 1.8,
    h2_ratio: float = 1.4,
    bold_as_h3: bool = True,
) -> tuple[int, str]:
    """Return (heading_level, text) for a block.

    heading_level: 0 = body text, 1 = h1, 2 = h2, 3 = h3.
    """
    text = blk.text_flat.strip()
    if not text:
        return 0, ""

    font_size = blk.dominant_font_size

    # Large font → heading
    if median_size > 0:
        ratio = font_size / median_size
        if ratio >= h1_ratio:
            return 1, text
        if ratio >= h2_ratio:
            return 2, text

    # Bold block that looks like a heading: short text, no period at end,
    # and NOT the same size as body text (avoids marking bold body as heading).
    if (bold_as_h3
            and blk.is_bold
            and len(text) < 150
            and not text.endswith(".")
            and blk.char_count < 200):
        return 3, text

    return 0, text


# ---------------------------------------------------------------------------
# Markdown assembly
# ---------------------------------------------------------------------------

def format_markdown(
    pages: List[CleanedPage],
    *,
    page_markers_enabled: bool = True,
    page_marker_fmt: str = "<!-- page: {page} -->",
    h1_ratio: float = 1.8,
    h2_ratio: float = 1.4,
    bold_as_h3: bool = True,
    do_merge_paragraphs: bool = True,
) -> str:
    """Convert cleaned pages into a single Markdown string."""

    median_size = _compute_median_font_size(pages)
    logger.info("Median body font size: %.1f pt", median_size)

    parts: list[str] = []

    for page in pages:
        # Page marker
        if page_markers_enabled:
            marker = page_marker_fmt.format(page=page.page_num)
            parts.append(marker)

        if page.extraction_failed:
            parts.append(f"> ⚠️ Page {page.page_num}: extraction failed.")
            continue

        if not page.blocks:
            continue

        page_segments: list[str] = []
        # Accumulate consecutive body blocks into one segment so that
        # merge_broken_lines can join mid-sentence breaks properly.
        body_buffer: list[str] = []

        def _flush_body():
            if body_buffer:
                page_segments.append("\n".join(body_buffer))
                body_buffer.clear()

        for blk in page.blocks:
            level, text = _classify_block(
                blk, median_size,
                h1_ratio=h1_ratio,
                h2_ratio=h2_ratio,
                bold_as_h3=bold_as_h3,
            )
            if not text:
                continue

            if level > 0:
                _flush_body()
                prefix = "#" * level
                page_segments.append(f"{prefix} {text}")
            else:
                # Collect the multi-line text from the block
                body = blk.text.strip()
                body_buffer.append(body)

        _flush_body()
        page_text = "\n\n".join(page_segments)
        parts.append(page_text)

    raw_md = "\n\n".join(parts)

    # Apply paragraph merging across the whole document
    if do_merge_paragraphs:
        raw_md = merge_broken_lines(raw_md)

    # Final whitespace normalization
    raw_md = re.sub(r"\n{3,}", "\n\n", raw_md)

    return raw_md.strip() + "\n"
