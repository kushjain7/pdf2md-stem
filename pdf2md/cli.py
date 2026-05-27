"""
cli.py — Command-line interface for pdf2md.

Usage:
    pdf2md --input <pdf_or_folder> --output <out_folder> [options]
"""

from __future__ import annotations

import logging
import random
import sys
import time
from pathlib import Path

import click
import yaml
from dotenv import load_dotenv

from pdf2md import __version__
from pdf2md.cleaner import clean_pages
from pdf2md.extractor import RawPage, iter_pages
from pdf2md.formatter import format_markdown

logger = logging.getLogger("pdf2md")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Config is shipped alongside cli.py inside the package directory tree.
# In an editable install the parent.parent resolves to the repo root;
# in a wheel install config.default.yaml should be at the same level.
_PACKAGE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PACKAGE_DIR.parent


def _find_default_config() -> Path | None:
    """Locate config.default.yaml — check package dir, then repo root."""
    for base in (_PACKAGE_DIR, _REPO_ROOT):
        candidate = base / "config.default.yaml"
        if candidate.exists():
            return candidate
    return None


def _load_config(config_path: str | None) -> dict:
    """Load YAML config, falling back to built-in defaults."""
    config: dict = {}
    defaults_path = _find_default_config()
    if defaults_path:
        logger.debug("Loading default config from %s", defaults_path)
        with open(defaults_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    else:
        logger.debug("No default config found; using hard-coded defaults")

    if config_path:
        logger.debug("Loading user config from %s", config_path)
        with open(config_path, "r", encoding="utf-8") as f:
            user_cfg = yaml.safe_load(f) or {}
        # Deep-ish merge: top-level dicts are merged, scalars are overwritten
        for section, values in user_cfg.items():
            if isinstance(values, dict) and isinstance(config.get(section), dict):
                config[section].update(values)
            else:
                config[section] = values
    return config


def _setup_logging(verbose: bool, log_file: str | None):
    """Configure logging to stderr + optional log file."""
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if log_file:
        file_handler = logging.FileHandler(log_file, encoding="utf-8", mode="a")
        handlers.append(file_handler)
    logging.basicConfig(level=level, format=fmt, datefmt=datefmt, handlers=handlers)


def _discover_pdfs(input_path: Path) -> list[Path]:
    """Return list of PDF files from a path (single file or directory)."""
    if input_path.is_file():
        if input_path.suffix.lower() == ".pdf":
            return [input_path]
        else:
            logger.error("Input file is not a PDF: %s", input_path)
            return []
    elif input_path.is_dir():
        pdfs = sorted(input_path.glob("*.pdf"))
        logger.info("Found %d PDF(s) in '%s'", len(pdfs), input_path)
        return pdfs
    else:
        logger.error("Input path does not exist: %s", input_path)
        return []


# ---------------------------------------------------------------------------
# Core conversion
# ---------------------------------------------------------------------------

def _convert_single(
    pdf_path: Path,
    output_dir: Path,
    config: dict,
    *,
    force_ocr: bool = False,
) -> bool:
    """Convert a single PDF to Markdown. Returns True on success."""
    t0 = time.time()
    logger.info("━" * 60)
    logger.info("Processing: %s", pdf_path.name)
    logger.info("━" * 60)

    ocr_cfg = config.get("ocr", {})
    ocr_threshold = ocr_cfg.get("auto_detect_threshold", 100)
    ocr_dpi = ocr_cfg.get("dpi", 200)
    ocr_lang = ocr_cfg.get("lang", "eng")
    ocr_tesseract_cmd = ocr_cfg.get("tesseract_cmd")
    from pdf2md.ocr import _build_ocr_cleanup_config
    ocr_cleanup_config = _build_ocr_cleanup_config(ocr_cfg.get("cleanup"))

    # Optional: pick random page indices (for testing)
    page_indices: list[int] | None = None
    random_pages = config.get("random_pages")
    if random_pages is not None and random_pages > 0:
        import fitz
        doc = fitz.open(str(pdf_path))
        try:
            total = doc.page_count
            n = min(random_pages, total)
            page_indices = sorted(random.sample(range(total), n))
            logger.info("Random pages: %d of %d — indices (1-based): %s", n, total, [i + 1 for i in page_indices])
        finally:
            doc.close()

    # OCR cache dir for resume: same output dir + PDF identity (stem + size)
    ocr_cache_dir = output_dir / ".ocr_cache" / f"{pdf_path.stem}_{pdf_path.stat().st_size}"

    try:
        # ── Step 1: Extract (text or OCR) ──
        t_extract_start = time.time()
        if force_ocr:
            from pdf2md.ocr import is_ocr_available, iter_pages_ocr
            if not is_ocr_available(ocr_tesseract_cmd):
                logger.error(
                    "OCR requested but not available. Install pytesseract and Pillow, "
                    "and install Tesseract from https://github.com/tesseract-ocr/tesseract. "
                    "On Windows, set ocr.tesseract_cmd in config to the path of tesseract.exe."
                )
                return False
            logger.info("Step 1/3: Extracting text via OCR (scanned PDF) …")
            max_pages_cfg = None if page_indices is not None else config.get("max_pages")
            pages = list(iter_pages_ocr(str(pdf_path), dpi=ocr_dpi, lang=ocr_lang, tesseract_cmd=ocr_tesseract_cmd, max_pages=max_pages_cfg, page_indices=page_indices, ocr_cleanup_config=ocr_cleanup_config, ocr_cache_dir=ocr_cache_dir))
        else:
            logger.info("Step 1/3: Extracting text …")
            pages = list(iter_pages(str(pdf_path), page_indices=page_indices))

        if not pages:
            logger.warning("No pages extracted from '%s'", pdf_path.name)
            return False

        total_chars = sum(p.char_count for p in pages)
        avg_chars_per_page = total_chars / len(pages) if pages else 0
        logger.info("Extracted %d pages, %d total characters (avg %.0f/page)", len(pages), total_chars, avg_chars_per_page)

        # Auto-detect scanned PDF: very low text per page → re-extract with OCR
        if not force_ocr and avg_chars_per_page < ocr_threshold:
            from pdf2md.ocr import is_ocr_available, iter_pages_ocr
            if is_ocr_available(ocr_tesseract_cmd):
                logger.info("Detected scanned PDF (avg %.0f chars/page < %d). Re-extracting with OCR …", avg_chars_per_page, ocr_threshold)
                max_pages_cfg = None if page_indices is not None else config.get("max_pages")
                pages = list(iter_pages_ocr(str(pdf_path), dpi=ocr_dpi, lang=ocr_lang, tesseract_cmd=ocr_tesseract_cmd, max_pages=max_pages_cfg, page_indices=page_indices, ocr_cleanup_config=ocr_cleanup_config, ocr_cache_dir=ocr_cache_dir))
                total_chars = sum(p.char_count for p in pages)
                logger.info("OCR extracted %d total characters", total_chars)
            else:
                logger.warning(
                    "PDF appears to be scanned (low text) but OCR is not available. "
                    "Install pytesseract and Tesseract, or use --ocr after installing."
                )

        # Optional: limit to first N pages (only when not using random_pages)
        if page_indices is None:
            max_pages = config.get("max_pages")
            if max_pages is not None and max_pages > 0:
                pages = pages[: max_pages]
                logger.info("Limited to first %d pages", len(pages))

        # ── Step 2: Clean ──
        logger.info("Step 2/3: Cleaning text …")
        hf_cfg = config.get("header_footer", {})
        clean_cfg = config.get("cleaning", {})
        cleaned = clean_pages(
            pages,
            remove_headers=hf_cfg.get("enabled", True),
            do_dehyphenate=clean_cfg.get("dehyphenate", True),
            do_merge=clean_cfg.get("merge_paragraphs", True),
            do_normalize=clean_cfg.get("normalize_whitespace", True),
            freq_threshold=hf_cfg.get("frequency_threshold", 0.6),
            lines_to_check=hf_cfg.get("lines_to_check", 3),
        )

        # ── Step 3: Format ──
        logger.info("Step 3/3: Formatting Markdown …")
        heading_cfg = config.get("heading", {})
        pm_cfg = config.get("page_markers", {})
        markdown = format_markdown(
            cleaned,
            page_markers_enabled=pm_cfg.get("enabled", True),
            page_marker_fmt=pm_cfg.get("format", "<!-- page: {page} -->"),
            h1_ratio=heading_cfg.get("h1_ratio", 1.8),
            h2_ratio=heading_cfg.get("h2_ratio", 1.4),
            bold_as_h3=heading_cfg.get("bold_as_h3", True),
            do_merge_paragraphs=clean_cfg.get("merge_paragraphs", True),
        )

        # ── Write output ──
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / (pdf_path.stem + ".md")
        out_file.write_text(markdown, encoding="utf-8")

        t_extract_elapsed = time.time() - t_extract_start
        n_pages = len(pages)
        elapsed = time.time() - t0
        md_size_kb = len(markdown.encode("utf-8")) / 1024
        avg_per_page = t_extract_elapsed / n_pages if n_pages else 0
        logger.info(
            "✓ %s → %s  |  %d pages  |  %.1f KB  |  %.1fs total  |  ~%.1fs/page (extract)",
            pdf_path.name, out_file.name, n_pages, md_size_kb, elapsed, avg_per_page,
        )
        return True

    except Exception as exc:
        logger.error("✗ Failed '%s': %s", pdf_path.name, exc, exc_info=True)
        return False


def _convert_with_marker(pdf_path: Path, output_dir: Path, config: dict) -> bool:
    """Convert a single PDF using Marker backend. Returns True on success."""
    try:
        from pdf2md.marker_backend import convert_with_marker
        pm_cfg = config.get("page_markers", {})
        convert_with_marker(
            pdf_path,
            output_dir,
            page_markers=pm_cfg.get("enabled", True),
            verbose=logger.isEnabledFor(logging.DEBUG),
        )
        return True
    except Exception as exc:
        logger.error("✗ Failed '%s': %s", pdf_path.name, exc, exc_info=True)
        return False


# ---------------------------------------------------------------------------
# CLI definition
# ---------------------------------------------------------------------------

@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="pdf2md")
@click.option(
    "--input", "-i", "input_path", required=True,
    type=click.Path(exists=True),
    help="Path to a single PDF file or a folder containing PDFs.",
)
@click.option(
    "--output", "-o", "output_dir", required=True,
    type=click.Path(),
    help="Output folder for generated .md files.",
)
@click.option(
    "--config", "-c", "config_path", default=None,
    type=click.Path(exists=True),
    help="Path to a YAML config file (merges with / overrides defaults).",
)
@click.option("--verbose", "-v", is_flag=True, help="Enable debug-level logging.")
@click.option(
    "--log-file", default=None,
    type=click.Path(),
    help="Also write logs to this file.",
)
@click.option(
    "--equations", "-e", is_flag=True, default=False,
    help="Use Marker backend for LaTeX equation extraction (slower, requires marker-pdf).",
)
@click.option(
    "--reconstruct", "-r", is_flag=True, default=False,
    help="Detect garbled equations and reconstruct them via Gemini API.",
)
@click.option(
    "--api-key", default=None, envvar="GEMINI_API_KEY",
    help="Gemini API key (or set GEMINI_API_KEY env var).",
)
@click.option(
    "--cache-file", default=None,
    help="Path to JSON file to cache intermediate reconstructed pages.",
)
@click.option(
    "--ocr", is_flag=True, default=False,
    help="Force OCR extraction for scanned PDFs (otherwise auto-detected when text is sparse).",
)
@click.option(
    "--max-pages", type=int, default=None,
    help="Limit conversion to the first N pages (useful for testing).",
)
@click.option(
    "--random-pages", type=int, default=None,
    help="Convert N randomly selected pages (useful for testing).",
)
@click.option(
    "--reconstruct-all-pages", is_flag=True, default=False,
    help="Send every page to the LLM for equation reconstruction (slower; use for math-heavy books).",
)
def main(input_path: str, output_dir: str, config_path: str | None,
         verbose: bool, log_file: str | None, equations: bool,
         reconstruct: bool, api_key: str | None, cache_file: str | None,
         ocr: bool, max_pages: int | None, random_pages: int | None,
         reconstruct_all_pages: bool = False):
    """pdf2md — Convert text-based PDFs into clean Markdown files.

    Extracts text from PDFs using PyMuPDF, detects headings from font metadata,
    removes repeated headers/footers, and produces one .md file per input PDF.

    Use --equations for Marker backend (GPU required, slow but accurate).
    Use --reconstruct for fast local extraction + Gemini equation reconstruction.

    \b
    Examples:
        pdf2md -i book.pdf -o output/
        pdf2md -i book.pdf -o output/ --reconstruct
        pdf2md -i book.pdf -o output/ --reconstruct --api-key AIza...
        pdf2md -i book.pdf -o output/ --equations
    """

    _setup_logging(verbose, log_file)
    load_dotenv()  # Load from .env if present

    t_run_start = time.time()
    logger.info("pdf2md v%s", __version__)
    config = _load_config(config_path)

    # Check if equations mode is requested
    if equations:
        from pdf2md.marker_backend import check_marker_available
        if not check_marker_available():
            logger.error(
                "marker-pdf is not installed. "
                "Install it with: pip install marker-pdf\n"
                "Or use the default mode without --equations."
            )
            sys.exit(1)
        logger.info("Using Marker backend (equation-aware mode)")

    pdfs = _discover_pdfs(Path(input_path))
    if not pdfs:
        logger.error("No PDFs found. Exiting.")
        sys.exit(1)

    if max_pages is not None:
        config = {**config, "max_pages": max_pages}
    if random_pages is not None:
        config = {**config, "random_pages": random_pages}

    succeeded = 0
    failed = 0

    for idx, pdf in enumerate(pdfs, 1):
        logger.info("[%d/%d] Starting %s", idx, len(pdfs), pdf.name)
        if equations:
            ok = _convert_with_marker(pdf, Path(output_dir), config)
        else:
            ok = _convert_single(pdf, Path(output_dir), config, force_ocr=ocr)
        if ok:
            succeeded += 1
        else:
            failed += 1

    # ── Equation Reconstruction via Gemini ──
    if reconstruct and succeeded > 0:
        import re
        from pdf2md.equation_reconstructor import reconstruct_equations

        out_dir = Path(output_dir)
        md_files = sorted(out_dir.glob("*.md"))
        for md_file in md_files:
            logger.info("━" * 60)
            logger.info("Reconstructing equations in %s", md_file.name)
            logger.info("━" * 60)

            md_text = md_file.read_text(encoding="utf-8")
            n_pages = len(re.findall(r"<!-- page: \d+ -->", md_text))

            # If no cache file given but reconstruct is requested, default to one in output dir
            use_cache = cache_file or str(out_dir / f"{md_file.stem}_eq_cache.json")
            logger.info("Reconstruction cache: %s (resume supported)", use_cache)

            use_reconstruct_all = reconstruct_all_pages or config.get("reconstruct_all_pages", False)
            if use_reconstruct_all:
                logger.info("Reconstructing ALL pages (--reconstruct-all-pages / config)")
            t_recon_start = time.time()
            reconstructed = reconstruct_equations(
                md_text,
                api_key=api_key,
                cache_file=use_cache,
                reconstruct_all_pages=use_reconstruct_all,
                output_file=str(md_file),
            )
            t_recon_elapsed = time.time() - t_recon_start
            # Final write (redundant when output_file was used, but ensures completeness)
            md_file.write_text(reconstructed, encoding="utf-8")
            avg_recon = t_recon_elapsed / n_pages if n_pages else 0
            logger.info(
                "✓ Updated %s with reconstructed equations  |  %d pages  |  %.1fs  |  ~%.1fs/page (reconstruct)",
                md_file.name, n_pages, t_recon_elapsed, avg_recon,
            )

    total_elapsed = time.time() - t_run_start
    logger.info("━" * 60)
    logger.info("DONE — %d succeeded, %d failed, %d total  |  total time %.1fs", succeeded, failed, len(pdfs), total_elapsed)
    logger.info("━" * 60)

    sys.exit(0 if succeeded > 0 else 1)


if __name__ == "__main__":
    main()
