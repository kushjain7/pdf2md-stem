"""
papers_cli.py — CLI entry point for the JEE Question Paper Processing Pipeline.

Usage:
    python -m pdf2md.papers_cli -i <papers_folder_or_file> -o <output_dir> \\
        --syllabus <syllabus_dir> [--api-key AIza...] [--year 2023] [--dry-run]

Pipeline layers:
    Layer 1: PDF → raw Markdown  (existing pdf2md extraction)
    Layer 2: Subject section splitter  (section_splitter.py)
    Layer 3: Question extraction + LaTeX formatting  (question_extractor.py)
    Layer 4: Chapter / topic tagging  (tagger.py)
    Layer 5: Write organized chapter files  (organizer.py)

All LLM responses are cached:
    <output_dir>/_cache/<paper_stem>_extraction_cache.json  (Layer 3)
    <output_dir>/_cache/<paper_stem>_tagging_cache.json     (Layer 4)
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import click

logger = logging.getLogger("pdf2md.papers")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_logging(verbose: bool, log_file: str | None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=level, format=fmt, datefmt=datefmt, handlers=handlers)


def _load_cache(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("Could not load cache %s: %s", path, e)
    return {}


def _save_cache(path: Path, cache: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning("Could not save cache %s: %s", path, e)


def _infer_paper_meta(stem: str) -> dict[str, str]:
    """
    Infer year and paper number from filename.
    Examples:
        "JEE_Advanced_2023_Paper_1"  → {year: "2023", paper: "Paper 1"}
        "jee_adv_2019_p2"            → {year: "2019", paper: "Paper 2"}
        "JEE_Adv_2024_1"             → {year: "2024", paper: "Paper 1"}
        "JEE_Adv_2021_2"             → {year: "2021", paper: "Paper 2"}
    """
    meta: dict[str, str] = {"year": "", "paper": "", "source_file": stem}

    year_match = re.search(r"(20\d{2}|19\d{2})", stem)
    if year_match:
        meta["year"] = year_match.group(1)

    # Try explicit "Paper N" or "pN" first
    paper_match = re.search(r"[Pp]aper[\s_\-]*([12])|[Pp][\s_\-]*([12])\b", stem)
    if paper_match:
        num = paper_match.group(1) or paper_match.group(2)
        meta["paper"] = f"Paper {num}"
    elif meta["year"]:
        # Fallback: look for a trailing _1 or _2 after the year
        suffix_match = re.search(rf"{meta['year']}[\s_\-]+([12])\b", stem)
        if suffix_match:
            meta["paper"] = f"Paper {suffix_match.group(1)}"

    return meta


def _build_llm_client(api_key: str | None) -> tuple[Any, str, str]:
    """Build LLM client; return (client, provider, model)."""
    from pdf2md.equation_reconstructor import _detect_provider
    key = (api_key
           or os.environ.get("GEMINI_API_KEY")
           or os.environ.get("OPENAI_API_KEY")
           or os.environ.get("MINIMAX_API_KEY")
           or os.environ.get("HF_TOKEN"))
    provider = _detect_provider(key)

    default_models = {
        "openai": "gpt-4o-mini",
        "minimax": "MiniMax-M2.5",
        "gemini": "gemini-flash-latest",
        "huggingface": "Qwen/Qwen2.5-72B-Instruct",
        "nvidia": "moonshotai/kimi-k2.5",
        "ollama": "qwen2.5:7b",
    }
    model = default_models.get(provider, "gpt-4o-mini")

    if provider == "gemini":
        from google import genai
        client = genai.Client(api_key=key, http_options={"timeout": 90000})
    elif provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=key)
    elif provider == "minimax":
        from openai import OpenAI
        base_url = os.environ.get("MINIMAX_BASE_URL", "https://api.minimax.io/v1")
        client = OpenAI(base_url=base_url, api_key=key)
    elif provider == "huggingface":
        from huggingface_hub import InferenceClient
        client = InferenceClient(token=key)
    elif provider == "ollama":
        from openai import OpenAI
        client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")
    else:
        from openai import OpenAI
        base_urls = {"nvidia": "https://integrate.api.nvidia.com/v1"}
        client = OpenAI(base_url=base_urls.get(provider, ""), api_key=key)

    logger.info("LLM provider: %s | model: %s", provider, model)
    return client, provider, model


def _convert_pdf_to_markdown(pdf_path: Path, raw_dir: Path) -> str | None:
    """
    Layer 1: Use the existing pdf2md extractor to get raw Markdown from a PDF.
    Returns the Markdown text (also written to raw_dir for debugging).
    """
    from pdf2md.extractor import iter_pages
    from pdf2md.ocr import iter_pages_ocr
    from pdf2md.cleaner import clean_pages
    from pdf2md.formatter import format_markdown

    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_md_path = raw_dir / f"{pdf_path.stem}.md"

    # If already extracted, reuse
    if raw_md_path.exists():
        logger.info("Raw markdown already exists: %s — reusing", raw_md_path.name)
        return raw_md_path.read_text(encoding="utf-8")

    logger.info("Layer 1: Extracting %s", pdf_path.name)
    try:
        # Auto-detect scanned vs text-layer (same logic as main cli.py)
        raw_pages = list(iter_pages(str(pdf_path)))
        avg_chars = (
            sum(p.char_count for p in raw_pages) / len(raw_pages)
            if raw_pages else 0
        )
        if avg_chars < 100:
            logger.info("Sparse text (avg %.0f chars/page) — using OCR", avg_chars)
            raw_pages = list(iter_pages_ocr(str(pdf_path)))

        cleaned = clean_pages(raw_pages)
        md_text = format_markdown(cleaned)
        raw_md_path.write_text(md_text, encoding="utf-8")
        logger.info("Raw markdown saved: %s (%d chars)", raw_md_path.name, len(md_text))
        return md_text

    except Exception as e:
        logger.error("PDF extraction failed for %s: %s", pdf_path.name, e)
        return None


def _process_paper(
    pdf_path: Path,
    output_dir: Path,
    syllabus_dir: Path,
    *,
    client: Any,
    provider: str,
    model: str,
    year_filter: str | None,
    subject_filter: str | None,
    dry_run: bool,
) -> list[dict[str, Any]]:
    """
    Process a single JEE paper PDF through all 5 layers.
    Returns the list of all extracted + tagged questions.
    """
    from pdf2md.section_splitter import split_paper
    from pdf2md.question_extractor import extract_questions
    from pdf2md.tagger import load_syllabus_indices, tag_questions

    stem = pdf_path.stem
    meta = _infer_paper_meta(stem)
    # Add the actual PDF filename for image backtracking
    meta["source_pdf"] = pdf_path.name

    # Skip if year filter doesn't match
    if year_filter and meta["year"] and meta["year"] != year_filter:
        logger.info("Skipping %s (year %s != filter %s)", stem, meta["year"], year_filter)
        return []

    logger.info("=" * 60)
    logger.info("Processing: %s  [year=%s, paper=%s]", stem, meta["year"], meta["paper"])
    logger.info("=" * 60)

    # == Layer 1: PDF → raw Markdown ==========================================
    raw_dir = output_dir / "_raw"
    md_text = _convert_pdf_to_markdown(pdf_path, raw_dir)
    if not md_text:
        return []

    # == Layer 2: Subject section splitting ===================================
    logger.info("Layer 2: Splitting into subject sections")
    sections = split_paper(md_text, client=client, provider=provider, model=model)
    for subj, text in sections.items():
        if subj != "preamble":
            logger.info("  %s: %d chars", subj, len(text))

    # == Load syllabus =========================================================
    syllabus_indices = load_syllabus_indices(syllabus_dir)

    # == Layer 3: Question extraction =========================================
    cache_dir = output_dir / "_cache"
    extraction_cache_path = cache_dir / f"{stem}_extraction_cache.json"
    extraction_cache = _load_cache(extraction_cache_path)

    subjects_to_process = ["physics", "chemistry", "math"]
    if subject_filter:
        norm = subject_filter.lower().replace("mathematics", "math").replace("maths", "math")
        subjects_to_process = [norm] if norm in subjects_to_process else subjects_to_process

    all_questions: list[dict[str, Any]] = []

    for subject in subjects_to_process:
        section_text = sections.get(subject, "")
        if not section_text:
            logger.info("Layer 3: No %s section found — skipping", subject)
            continue

        logger.info("Layer 3: Extracting %s questions", subject)
        questions = extract_questions(
            section_text,
            subject,
            client=client,
            provider=provider,
            model=model,
            paper_meta={**meta, "subject": subject},
            cache=extraction_cache,
            rate_limit_delay=1.0,
        )
        all_questions.extend(questions)

    _save_cache(extraction_cache_path, extraction_cache)
    logger.info("Layer 3 complete: %d total questions extracted", len(all_questions))

    # == Layer 4: Tagging ======================================================
    tagging_cache_path = cache_dir / f"{stem}_tagging_cache.json"
    tagging_cache = _load_cache(tagging_cache_path)

    logger.info("Layer 4: Tagging %d questions with chapter/topic", len(all_questions))
    tagged_questions = tag_questions(
        all_questions,
        syllabus_indices,
        client=client,
        provider=provider,
        model=model,
        cache=tagging_cache,
        rate_limit_delay=0.3,
    )

    _save_cache(tagging_cache_path, tagging_cache)

    return tagged_questions


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

@click.command(name="papers", context_settings={"help_option_names": ["-h", "--help"]})
@click.option("-i", "--input", "input_path", required=True, type=click.Path(exists=True),
              help="Folder of JEE Advanced paper PDFs, or a single PDF.")
@click.option("-o", "--output", "output_dir", required=True, type=click.Path(),
              help="Output folder for organized chapter files.")
@click.option("--syllabus", "syllabus_dir",
              default=r"c:\Personal\EdAI\Features\AI tutor\JEE\Syllabus",
              show_default=True, type=click.Path(),
              help="Folder containing the 3 syllabus JSON files.")
@click.option("--api-key", default=None, envvar="GEMINI_API_KEY",
              help="LLM API key. Auto-detected from GEMINI_API_KEY / OPENAI_API_KEY / MINIMAX_API_KEY env vars.")
@click.option("--year", "year_filter", default=None,
              help="Process only papers from this year (e.g. 2023).")
@click.option("--subject", "subject_filter", default=None,
              help="Process only this subject: physics | chemistry | math.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Extract and tag questions but do not write chapter files.")
@click.option("--log-file", default=None, type=click.Path(),
              help="Also write logs to this file.")
@click.option("-v", "--verbose", is_flag=True, default=False,
              help="Enable debug-level logging.")
def main(
    input_path: str,
    output_dir: str,
    syllabus_dir: str,
    api_key: str | None,
    year_filter: str | None,
    subject_filter: str | None,
    dry_run: bool,
    log_file: str | None,
    verbose: bool,
) -> None:
    """
    pdf2md papers — Convert JEE Advanced question papers into organized chapter files.

    Each output chapter file contains all questions for that chapter across all
    processed papers, with YAML frontmatter tags (year, paper, type, chapter, topic).

    Examples:

        papers -i papers/ -o output/question_papers/ --syllabus JEE/

        papers -i JEE_Advanced_2023_Paper1.pdf -o output/ --year 2023

        papers -i papers/ -o output/ --subject chemistry --dry-run
    """
    _setup_logging(verbose, log_file)
    t_start = time.time()

    # Discover PDFs
    inp = Path(input_path)
    if inp.is_file():
        pdfs = [inp]
    else:
        pdfs = sorted(inp.rglob("*.pdf"))
        logger.info("Found %d PDF(s) in %s", len(pdfs), inp)

    if not pdfs:
        logger.error("No PDFs found at %s", input_path)
        sys.exit(1)

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    syllabus_path = Path(syllabus_dir)
    if not syllabus_path.exists():
        logger.error("Syllabus directory not found: %s", syllabus_dir)
        sys.exit(1)

    # Build LLM client
    client, provider, model = _build_llm_client(api_key)

    # Process each paper
    all_tagged_questions: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for pdf_path in pdfs:
        try:
            tagged = _process_paper(
                pdf_path, out, syllabus_path,
                client=client, provider=provider, model=model,
                year_filter=year_filter,
                subject_filter=subject_filter,
                dry_run=dry_run,
            )
            all_tagged_questions.extend(tagged)
            succeeded += 1
        except Exception as e:
            logger.error("Failed to process %s: %s", pdf_path.name, e, exc_info=True)
            failed += 1

    # == Layer 5: Organize and write chapter files =============================
    from pdf2md.organizer import write_chapter_files

    logger.info("=" * 60)
    logger.info(
        "Layer 5: Organizing %d questions from %d paper(s)",
        len(all_tagged_questions), succeeded,
    )
    logger.info("=" * 60)

    stats = write_chapter_files(all_tagged_questions, out, dry_run=dry_run)

    # Summary
    elapsed = time.time() - t_start
    total_q = len(all_tagged_questions)
    tagged_q = sum(1 for q in all_tagged_questions if q.get("chapter_id"))
    untagged_q = total_q - tagged_q
    chapter_files = len([p for p in stats if not str(p).endswith("untagged_questions.md")])

    logger.info("=" * 60)
    logger.info("DONE in %.1fs", elapsed)
    logger.info("  PDFs processed:    %d succeeded, %d failed", succeeded, failed)
    logger.info("  Questions total:   %d", total_q)
    logger.info("  Tagged:            %d (%.0f%%)", tagged_q, 100 * tagged_q / max(total_q, 1))
    logger.info("  Untagged:          %d", untagged_q)
    logger.info("  Chapter files:     %d", chapter_files)
    if dry_run:
        logger.info("  (DRY RUN — no files written)")
    logger.info("=" * 60)

    sys.exit(0 if succeeded > 0 else 1)


if __name__ == "__main__":
    main()
