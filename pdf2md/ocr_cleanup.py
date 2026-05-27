"""
ocr_cleanup.py — Post-process OCR output to remove watermarks and fix common math/OCR errors.

- Strips known header/footer lines (e.g. "downloaded from jeemain.guru").
- Removes blocks of standalone question numbers (e.g. "51." "52." ... "60.") that are sidebar/index artifacts.
- Applies common OCR-to-math substitutions (x* → x², x? → x², ¥ → √, @ → ×, etc.).
"""

from __future__ import annotations

import logging
import re
from typing import Sequence

logger = logging.getLogger("pdf2md.ocr_cleanup")

# Default watermark/footer phrases to strip (case-insensitive, line must match or contain)
DEFAULT_STRIP_LINES: list[str] = [
    r"downloaded\s+from\s+jeemain\.guru",
    r"downloaded\s+from\s+jeemainguru",
    r"^\s*cengage\s*$",
    r"^\s*©\s*cengage\s*$",
]

# Default regex substitutions for OCR math: (pattern, replacement)
# Order matters: more specific first.
DEFAULT_MATH_SUBSTITUTIONS: list[tuple[str, str]] = [
    # Square root: ¥ often OCR'd for √ (or \sqrt in LaTeX context)
    (r"¥\s*\{([^}]+)\}", r"\\sqrt{\1}"),   # ¥{6} → \sqrt{6}
    (r"¥\s*(\d+)", r"\\sqrt{\1}"),          # ¥6 → \sqrt{6}
    (r"¥(?=[a-zA-Z(])", r"\\sqrt"),         # ¥x → \sqrtx (LLM will fix braces)
    (r"¥", "√"),                             # bare ¥ → √ (fallback)
    # Powers: variable* or variable? often OCR'd for variable² (superscript 2)
    (r"([a-zA-Zα-ωΑ-Ω])\*(\s|$|[+\-),\]/=])", r"\1²\2"),
    (r"([a-zA-Zα-ωΑ-Ω])\?(\s|$|[+\-),\]/=])", r"\1²\2"),
    # @ between terms in equations often OCR'd for × (multiplication)
    (r"\)\s*@\s*\(", ") × ("),
    (r"(\d)\s*@\s*(\d)", r"\1 × \2"),
    (r"(\d)\s*@\s*([a-zA-Z])", r"\1 × \2"),
    (r"([a-zA-Z])\s*@\s*(\d)", r"\1 × \2"),
    # @? in (x @? - ...) style → x²
    (r"@\?(\s*[-+=)])", r"x²\1"),
    # # in "Eliminating #" / "Eliminating β" context
    (r"Eliminating\s+#\s+from", "Eliminating β from"),
    # "text" misread for "c" in subscripts: b,' text d, → b, c, d,
    (r"b,\s*[\'']\s*text\s*d,", "b, c, d,"),
    # OCR often reads √ as V: "V(" or "Vx" in equation context → √ (fixed-width lookbehind only)
    (r"^V(?=\()", "√"),
    (r"(?<=[=\s+\-*/(])V(?=\()", "√"),
    (r"^Vx\b", "√x"),
    (r"(?<=[=\s+\-*/(])Vx\b", "√x"),
    # ── Vector notation: OCR reads → (arrow) as "-+", "--+", "---+", "~" ──
    # Standalone arrow-only lines (just dashes and plus) → remove (rendered as stray separators)
    # Inline "-+ letter" or "letter -+" → "→letter" placeholder (LLM will convert to \vec)
    (r"(?<!\w)--+\+\s*([a-zA-Z])\b", r"→\1"),   # --+ a  →  →a
    (r"\b([a-zA-Z])\s*--+\+(?!\w)", r"→\1"),      # a --+  →  →a
    (r"(?<!\w)-\+\s*([a-zA-Z])\b", r"→\1"),        # -+ a   →  →a
    (r"\b([a-zA-Z])\s*-\+(?!\w)", r"→\1"),          # a -+   →  →a
    # Standalone hat-marker lines: a line of only "A", "/\", "1\" chars → remove (hat is rendered separately)
    # These appear above the i j k unit vector line in scanned vector books
    (r"(?m)^\s*([A/\\1]{1,3}\s*){2,}\s*$", ""),
    # Common: 0 (zero) vs O (letter) in "= 0" is usually correct; #° might be ≠ or similar - skip ambiguous
]

# Minimum consecutive "standalone number." lines to treat as block to remove
STANDALONE_NUMBER_BLOCK_MIN = 5
# Regex for a line that is only optional spaces + digits + optional comma/period + optional spaces
STANDALONE_NUMBER_RE = re.compile(r"^\s*\d+\s*[.,]?\s*$")


def _strip_watermark_lines(text: str, strip_patterns: Sequence[str]) -> str:
    """Remove lines that match any of the given patterns (case-insensitive)."""
    if not strip_patterns:
        return text
    lines = text.split("\n")
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        remove = False
        for pat in strip_patterns:
            if re.search(pat, stripped, re.IGNORECASE):
                remove = True
                break
        if not remove:
            out.append(line)
    return "\n".join(out)


def _strip_standalone_number_blocks(text: str, min_consecutive: int = STANDALONE_NUMBER_BLOCK_MIN) -> str:
    """Remove blocks of consecutive lines that are only a number and period (e.g. '51.' '52.' ...)."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not STANDALONE_NUMBER_RE.match(line.strip()):
            out.append(line)
            i += 1
            continue
        # Start of a potential block of standalone numbers
        block_start = i
        while i < len(lines) and STANDALONE_NUMBER_RE.match(lines[i].strip()):
            i += 1
        block_len = i - block_start
        if block_len >= min_consecutive:
            # Skip this block (don't append)
            logger.debug("Removed block of %d standalone number lines", block_len)
        else:
            for j in range(block_start, i):
                out.append(lines[j])
    return "\n".join(out)


def _apply_math_substitutions(text: str, substitutions: Sequence[tuple[str, str]]) -> str:
    """Apply regex substitutions in order."""
    result = text
    for pattern, replacement in substitutions:
        result = re.sub(pattern, replacement, result)
    return result


def clean_ocr_text(
    text: str,
    *,
    strip_patterns: Sequence[str] | None = None,
    strip_standalone_number_blocks: bool = True,
    math_substitutions: Sequence[tuple[str, str]] | None = None,
    standalone_block_min: int = STANDALONE_NUMBER_BLOCK_MIN,
) -> str:
    """
    Clean OCR output: remove watermarks, standalone number blocks, and apply math substitutions.

    Parameters
    ----------
    text : str
        Raw OCR text (single page or full document).
    strip_patterns : list of str, optional
        Regex patterns for lines to remove (case-insensitive). If None, uses DEFAULT_STRIP_LINES.
    strip_standalone_number_blocks : bool
        If True, remove blocks of 5+ consecutive lines that are only "N." or "N,".
    math_substitutions : list of (pattern, replacement), optional
        Regex substitutions for OCR math errors. If None, uses DEFAULT_MATH_SUBSTITUTIONS.
    standalone_block_min : int
        Minimum consecutive standalone-number lines to remove as a block.
    """
    if not text or not text.strip():
        return text

    patterns = strip_patterns if strip_patterns is not None else DEFAULT_STRIP_LINES
    subs = math_substitutions if math_substitutions is not None else DEFAULT_MATH_SUBSTITUTIONS

    result = _strip_watermark_lines(text, patterns)
    if strip_standalone_number_blocks:
        result = _strip_standalone_number_blocks(result, min_consecutive=standalone_block_min)
    result = _apply_math_substitutions(result, subs)

    # Collapse excessive blank lines (4+ → 2)
    result = re.sub(r"\n{4,}", "\n\n\n", result)
    return result.strip()
