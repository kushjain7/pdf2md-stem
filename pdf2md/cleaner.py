"""
cleaner.py — Text cleaning and normalization for extracted PDF text.

Responsibilities:
  - Detect and remove repeated headers/footers across pages
  - Dehyphenate words split across line breaks
  - Merge broken paragraphs across consecutive blocks
  - Normalize whitespace
  - Strip standalone page-number blocks
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import List

from pdf2md.extractor import RawPage, TextBlock

logger = logging.getLogger("pdf2md.cleaner")


@dataclass
class CleanedPage:
    """A page after text cleaning, ready for Markdown formatting."""
    page_num: int
    blocks: List[TextBlock] = field(default_factory=list)
    extraction_failed: bool = False


# ---------------------------------------------------------------------------
# Header / Footer detection
# ---------------------------------------------------------------------------

def _normalize_for_compare(text: str) -> str:
    """Normalize text for fuzzy comparison: lowercase, strip digits & punctuation, collapse whitespace."""
    text = text.lower().strip()
    text = re.sub(r"\d+", "", text)          # remove page numbers
    text = re.sub(r"[^\w\s]", "", text)      # remove punctuation
    text = re.sub(r"\s+", " ", text)         # collapse whitespace
    return text.strip()


def _detect_header_footer_patterns(
    pages: List[RawPage],
    lines_to_check: int = 3,
    freq_threshold: float = 0.6,
) -> set[str]:
    """Return set of normalized strings that repeat as header/footer on many pages."""
    if len(pages) < 4:
        return set()

    top_counter: Counter = Counter()
    bottom_counter: Counter = Counter()

    for page in pages:
        if not page.blocks:
            continue

        # Top blocks
        seen_top: set[str] = set()
        for blk in page.blocks[:lines_to_check]:
            norm = _normalize_for_compare(blk.text_flat)
            if len(norm) > 2 and norm not in seen_top:
                top_counter[norm] += 1
                seen_top.add(norm)

        # Bottom blocks
        seen_bot: set[str] = set()
        for blk in page.blocks[-lines_to_check:]:
            norm = _normalize_for_compare(blk.text_flat)
            if len(norm) > 2 and norm not in seen_bot:
                bottom_counter[norm] += 1
                seen_bot.add(norm)

    threshold = len(pages) * freq_threshold
    patterns = set()
    for text, count in top_counter.items():
        if count >= threshold:
            patterns.add(text)
            logger.info("Detected header pattern: '%s' (%d/%d pages)", text, count, len(pages))
    for text, count in bottom_counter.items():
        if count >= threshold:
            patterns.add(text)
            logger.info("Detected footer pattern: '%s' (%d/%d pages)", text, count, len(pages))

    return patterns


def _is_header_footer(blk: TextBlock, patterns: set[str]) -> bool:
    """Check if a block matches any known header/footer pattern."""
    if not patterns:
        return False
    norm = _normalize_for_compare(blk.text_flat)
    return norm in patterns


# ---------------------------------------------------------------------------
# Page-number detection
# ---------------------------------------------------------------------------

_PAGE_NUM_RE = re.compile(r"^\s*\d{1,4}\s*$")


def _is_page_number(blk: TextBlock) -> bool:
    """Return True if the block is just a standalone number (likely a page number)."""
    text = blk.text_flat.strip()
    return bool(_PAGE_NUM_RE.match(text))


# ---------------------------------------------------------------------------
# Text normalization functions
# ---------------------------------------------------------------------------

def dehyphenate(text: str) -> str:
    """Rejoin words split by hyphens at line breaks.

    'exam-\\nple' → 'example'
    'state-of-the-art' is preserved (no newline after hyphen).
    """
    return re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)


def normalize_whitespace(text: str) -> str:
    """Collapse excessive whitespace."""
    text = re.sub(r"[ \t]+\n", "\n", text)       # trailing spaces on lines
    text = re.sub(r"\n{3,}", "\n\n", text)        # 3+ blank lines → 2
    text = re.sub(r"[ \t]{2,}", " ", text)        # multiple spaces → 1
    return text.strip()


def merge_broken_lines(text: str) -> str:
    """Merge lines that were broken mid-sentence.

    Lines ending without sentence-terminal punctuation are joined to the next line
    with a space.  Blank lines are treated as paragraph separators and kept.
    """
    lines = text.split("\n")
    merged: list[str] = []
    buf = ""

    for line in lines:
        stripped = line.strip()

        if not stripped:
            # Blank line → paragraph break
            if buf:
                merged.append(buf)
                buf = ""
            merged.append("")
            continue

        if buf:
            # Does previous buffer end with sentence-final punctuation?
            if re.search(r'[.!?:;"\')\]]\s*$', buf):
                merged.append(buf)
                buf = stripped
            else:
                buf += " " + stripped
        else:
            buf = stripped

    if buf:
        merged.append(buf)

    return "\n".join(merged)


# ---------------------------------------------------------------------------
# Main cleaning pipeline
# ---------------------------------------------------------------------------

def clean_pages(
    pages: List[RawPage],
    *,
    remove_headers: bool = True,
    do_dehyphenate: bool = True,
    do_merge: bool = True,
    do_normalize: bool = True,
    freq_threshold: float = 0.6,
    lines_to_check: int = 3,
) -> List[CleanedPage]:
    """Run the full cleaning pipeline on a list of RawPages.

    1. Detect header/footer patterns across all pages.
    2. Per page: remove header/footer blocks, strip page-number blocks.
    3. Apply text-level cleaning (dehyphenation, line merging, whitespace).
    """

    # Step 1: detect header/footer patterns
    hf_patterns: set[str] = set()
    if remove_headers:
        hf_patterns = _detect_header_footer_patterns(
            pages,
            lines_to_check=lines_to_check,
            freq_threshold=freq_threshold,
        )

    cleaned: list[CleanedPage] = []
    hf_removed_count = 0
    pn_removed_count = 0

    for page in pages:
        if not page.blocks:
            cleaned.append(CleanedPage(
                page_num=page.page_num,
                extraction_failed=True,
            ))
            continue

        kept_blocks: list[TextBlock] = []
        for blk in page.blocks:
            # Remove header/footer matches
            if _is_header_footer(blk, hf_patterns):
                hf_removed_count += 1
                continue
            # Remove standalone page numbers
            if _is_page_number(blk):
                pn_removed_count += 1
                continue
            kept_blocks.append(blk)

        # Step 3: apply text-level cleaning to each block
        # We work on the block's full text (multi-line) rather than individual spans
        for blk in kept_blocks:
            for ln in blk.lines:
                for span in ln.spans:
                    t = span.text
                    if do_dehyphenate:
                        t = dehyphenate(t)
                    if do_normalize:
                        t = normalize_whitespace(t)
                    span.text = t

        cleaned.append(CleanedPage(
            page_num=page.page_num,
            blocks=kept_blocks,
        ))

    logger.info(
        "Cleaned %d pages — removed %d header/footer blocks, %d page-number blocks, "
        "%d header/footer patterns detected",
        len(cleaned), hf_removed_count, pn_removed_count, len(hf_patterns),
    )
    return cleaned
