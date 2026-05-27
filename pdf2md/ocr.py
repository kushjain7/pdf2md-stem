"""
ocr.py — OCR for scanned PDFs using Tesseract.

When a PDF has little or no extractable text (scanned pages), render each page
to an image and run Tesseract OCR to produce text. Output is structured as
RawPage so the rest of the pipeline (cleaner, formatter, reconstructor) works unchanged.

Requires: pip install pytesseract Pillow
          Tesseract engine installed on the system (https://github.com/tesseract-ocr/tesseract)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Generator

import fitz  # PyMuPDF

from pdf2md.extractor import RawPage, raw_page_from_plain_text

logger = logging.getLogger("pdf2md.ocr")

# Optional imports for OCR
try:
    import pytesseract
    # Allow overriding the Tesseract binary path via environment variable
    _tess_cmd = os.environ.get("TESSERACT_CMD")
    if _tess_cmd:
        pytesseract.pytesseract.tesseract_cmd = _tess_cmd
except ImportError:
    pytesseract = None  # type: ignore

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore


def is_ocr_available(tesseract_cmd: str | None = None) -> bool:
    """Return True if pytesseract and PIL are available and Tesseract is installed."""
    if pytesseract is None or Image is None:
        return False
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _render_page_to_image(doc: fitz.Document, page_index: int, dpi: int = 200) -> "Image.Image":
    """Render a single PDF page to a PIL Image for OCR."""
    if Image is None:
        raise RuntimeError("PIL (Pillow) is required for OCR. Install with: pip install Pillow")
    page = doc.load_page(page_index)
    # Scale for desired DPI (72 is default PDF resolution)
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    # PyMuPDF pixmap to PIL: pix.samples is bytes in RGB
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    return img


def ocr_image(image: "Image.Image", lang: str = "eng") -> str:
    """Run Tesseract OCR on a PIL Image and return text."""
    if pytesseract is None:
        raise RuntimeError("pytesseract is required for OCR. Install with: pip install pytesseract")
    return pytesseract.image_to_string(image, lang=lang).strip()


def extract_page_with_ocr(
    doc: fitz.Document,
    page_index: int,
    *,
    dpi: int = 200,
    lang: str = "eng",
    ocr_cleanup_config: dict | None = None,
) -> RawPage:
    """Extract text from a single page using OCR. Returns a RawPage."""
    page = doc.load_page(page_index)
    img = _render_page_to_image(doc, page_index, dpi=dpi)
    text = ocr_image(img, lang=lang)
    if ocr_cleanup_config and text:
        from pdf2md.ocr_cleanup import clean_ocr_text
        text = clean_ocr_text(
            text,
            strip_patterns=ocr_cleanup_config.get("strip_patterns"),
            strip_standalone_number_blocks=ocr_cleanup_config.get("strip_standalone_number_blocks", True),
            math_substitutions=ocr_cleanup_config.get("math_substitutions"),
            standalone_block_min=ocr_cleanup_config.get("standalone_block_min", 5),
        )
    return raw_page_from_plain_text(
        page_num=page_index + 1,
        text=text,
        width=page.rect.width,
        height=page.rect.height,
    )


def _build_ocr_cleanup_config(cleanup_section: dict | None) -> dict | None:
    """Build kwargs for clean_ocr_text from config ocr.cleanup section."""
    if not cleanup_section or not cleanup_section.get("enabled", True):
        return None
    strip_lines = cleanup_section.get("strip_lines")
    if strip_lines is None:
        strip_lines = [
            r"downloaded\s+from\s+jeemain\.guru",
            r"downloaded\s+from\s+jeemainguru",
            r"^\s*cengage\s*$",
        ]
    use_math_subs = cleanup_section.get("apply_math_substitutions", True)
    from pdf2md.ocr_cleanup import DEFAULT_MATH_SUBSTITUTIONS
    return {
        "strip_patterns": strip_lines,
        "strip_standalone_number_blocks": cleanup_section.get("strip_standalone_number_blocks", True),
        "standalone_block_min": cleanup_section.get("standalone_block_min", 5),
        "math_substitutions": DEFAULT_MATH_SUBSTITUTIONS if use_math_subs else [],
    }


def iter_pages_ocr(
    pdf_path: str,
    *,
    dpi: int = 200,
    lang: str = "eng",
    tesseract_cmd: str | None = None,
    max_pages: int | None = None,
    page_indices: list[int] | None = None,
    ocr_cleanup_config: dict | None = None,
    ocr_cache_dir: str | Path | None = None,
) -> Generator[RawPage, None, None]:
    """
    Yield one RawPage per page using OCR. Use for scanned PDFs with no text layer.
    If max_pages is set (and page_indices is not), only the first max_pages pages are processed.
    If page_indices is given (0-based), only those pages are processed.
    If ocr_cache_dir is set, each page's OCR result is saved there (page_0001.json, ...).
    On subsequent runs, cached pages are loaded instead of re-OCR so conversion can resume after a crash.
    """
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    if not is_ocr_available(tesseract_cmd):
        raise RuntimeError(
            "OCR is not available. Install pytesseract and Pillow, and ensure "
            "Tesseract is installed on your system (https://github.com/tesseract-ocr/tesseract)."
        )
    cache_path = Path(ocr_cache_dir) if ocr_cache_dir else None
    if cache_path:
        cache_path.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_path)
    try:
        total = doc.page_count
        if page_indices is not None:
            indices = [i for i in page_indices if 0 <= i < total]
        elif max_pages is not None and max_pages > 0:
            indices = list(range(min(total, max_pages)))
        else:
            indices = list(range(total))
        logger.info("Opened '%s' for OCR — %d pages at %d DPI%s", pdf_path, total, dpi, f" (processing {len(indices)} selected)" if page_indices is not None or (max_pages and max_pages < total) else "")
        if cache_path:
            logger.info("OCR cache: %s (resume supported)", cache_path)

        for i in indices:
            page_num = i + 1
            cache_file = cache_path / f"page_{page_num:04d}.json" if cache_path else None

            if cache_file and cache_file.exists():
                try:
                    with open(cache_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    raw = raw_page_from_plain_text(
                        page_num=page_num,
                        text=data.get("text", ""),
                        width=data.get("width", 0),
                        height=data.get("height", 0),
                    )
                    logger.debug("[Page %d] Loaded from OCR cache", page_num)
                    yield raw
                    continue
                except Exception as exc:
                    logger.warning("OCR cache read failed for page %d: %s — re-OCR", page_num, exc)

            try:
                raw = extract_page_with_ocr(
                    doc, i, dpi=dpi, lang=lang, ocr_cleanup_config=ocr_cleanup_config
                )
                if cache_file:
                    with open(cache_file, "w", encoding="utf-8") as f:
                        json.dump(
                            {"text": raw.full_text, "width": raw.width, "height": raw.height},
                            f,
                            ensure_ascii=False,
                            indent=0,
                        )
                yield raw
            except Exception as exc:
                logger.warning("Page %d OCR failed: %s", page_num, exc)
                yield RawPage(page_num=page_num)
    finally:
        doc.close()
