"""
marker_backend.py — Equation-aware PDF-to-Markdown conversion using Marker.

Uses the Marker library (deep learning models) to convert PDFs with proper
LaTeX equation extraction.  Slower than the default PyMuPDF pipeline but
produces readable equations like $dB = \\frac{\\mu_0 I dl \\sin\\theta}{4\\pi r^2}$.

Requires:  pip install marker-pdf  (+ PyTorch)
"""

from __future__ import annotations

import logging
import re
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("pdf2md.marker")


def _ensure_pylibs_on_path() -> None:
    """Add C:\\pylibs to sys.path if it exists (Windows long-path workaround)."""
    pylibs = Path("C:/pylibs")
    if pylibs.is_dir() and str(pylibs) not in sys.path:
        sys.path.insert(0, str(pylibs))


def check_marker_available() -> bool:
    """Return True if marker-pdf is importable."""
    _ensure_pylibs_on_path()
    try:
        from marker.converters.pdf import PdfConverter  # noqa: F401
        return True
    except ImportError:
        return False


def convert_with_marker(
    pdf_path: Path,
    output_dir: Path,
    *,
    page_markers: bool = True,
    verbose: bool = False,
) -> Path:
    """
    Convert a single PDF to Markdown using Marker.

    Parameters
    ----------
    pdf_path : Path
        Input PDF file.
    output_dir : Path
        Directory to write the .md file to.
    page_markers : bool
        If True, inject <!-- page: N --> markers.
    verbose : bool
        Extra logging.

    Returns
    -------
    Path
        Path to the generated .md file.
    """
    _ensure_pylibs_on_path()

    t0 = time.perf_counter()

    # Import marker components
    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    from marker.output import text_from_rendered

    logger.info("Loading Marker models (first run downloads ~1 GB)…")
    model_dict = create_model_dict()

    converter = PdfConverter(artifact_dict=model_dict)

    logger.info("Converting %s with Marker…", pdf_path.name)
    rendered = converter(str(pdf_path))

    # Extract text from rendered output
    md_text, _, _ = text_from_rendered(rendered)

    # Post-process: inject page markers if requested
    if page_markers:
        md_text = _inject_page_markers(md_text)

    # Clean up excessive whitespace
    md_text = _clean_marker_output(md_text)

    # Write output
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{pdf_path.stem}.md"
    out_path.write_text(md_text, encoding="utf-8")

    elapsed = time.perf_counter() - t0
    size_kb = out_path.stat().st_size / 1024
    logger.info(
        "✓ %s → %s  |  %.1f KB  |  %.1fs",
        pdf_path.name, out_path.name, size_kb, elapsed,
    )

    return out_path


def _inject_page_markers(md_text: str) -> str:
    """
    Marker outputs page breaks as horizontal rules or similar markers.
    Try to detect page boundaries and inject <!-- page: N --> comments.
    
    Marker typically inserts page breaks as `\\n\\n---\\n\\n` or similar.
    If no obvious markers, we inject a single page 1 marker at the start.
    """
    # Check if marker already injected page info
    if "<!-- page:" in md_text:
        return md_text

    # Marker uses \n\n---\n\n as page separators in some versions
    # or \n---\n or similar horizontal rule patterns
    page_break_pattern = re.compile(r'\n\s*---\s*\n')
    
    parts = page_break_pattern.split(md_text)
    
    if len(parts) > 1:
        # Page breaks found — inject markers
        result_parts = []
        for i, part in enumerate(parts, 1):
            marker = f"<!-- page: {i} -->\n\n"
            result_parts.append(marker + part.strip())
        return "\n\n".join(result_parts)
    else:
        # No page breaks detected; just add page 1 marker
        return f"<!-- page: 1 -->\n\n{md_text}"


def _clean_marker_output(md_text: str) -> str:
    """Light cleanup of Marker's output."""
    # Remove excessive blank lines (more than 2 consecutive)
    md_text = re.sub(r'\n{4,}', '\n\n\n', md_text)
    # Ensure file ends with single newline
    md_text = md_text.rstrip() + "\n"
    return md_text
