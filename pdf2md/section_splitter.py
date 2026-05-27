"""
section_splitter.py — Split a JEE Advanced paper (raw Markdown) into
Physics, Chemistry, and Mathematics sections.

Strategy
--------
1. Try regex first: look for known section-header patterns that appear in
   JEE Advanced papers across years.  If all three subjects are found with
   confident boundaries, return immediately without any LLM call.
2. If regex is ambiguous or misses a section, fall back to a single LLM call
   that identifies the page numbers / markers where each section starts.

The function always returns a dict:
    {
        "physics":   "<markdown text for physics section>",
        "chemistry": "<markdown text for chemistry section>",
        "math":      "<markdown text for math section>",
        "preamble":  "<instructions / cover page before first section>",
    }
Values may be empty strings if the section was not found.
"""

from __future__ import annotations

import logging
import re
from typing import NamedTuple

logger = logging.getLogger("pdf2md.section_splitter")

# ---------------------------------------------------------------------------
# Subject label patterns (case-insensitive)
# JEE Advanced papers use many different header styles across years.
# ---------------------------------------------------------------------------
_PHY_PATTERNS = [
    r"section[\s\-–:]*(?:1|i|one)[^\n]*physics",
    r"part[\s\-–:]*(?:1|i|one)[^\n]*physics",
    r"physics[\s\-–:]*(?:section|part)?[\s\-–:]*(?:1|i|one)?",
    r"^\s*physics\s*$",
    r"paper[\s\-–:]*\d[^\n]*physics",
    r"subject\s*:?\s*physics",
    r"\bphysics\b",
]

_CHEM_PATTERNS = [
    r"section[\s\-–:]*(?:2|ii|two)[^\n]*chem",
    r"part[\s\-–:]*(?:2|ii|two)[^\n]*chem",
    r"chemistry[\s\-–:]*(?:section|part)?[\s\-–:]*(?:2|ii|two)?",
    r"^\s*chemistry\s*$",
    r"subject\s*:?\s*chemistry",
    r"\bchemistry\b",
]

_MATH_PATTERNS = [
    r"section[\s\-–:]*(?:3|iii|three)[^\n]*math",
    r"part[\s\-–:]*(?:3|iii|three)[^\n]*math",
    r"mathematics[\s\-–:]*(?:section|part)?[\s\-–:]*(?:3|iii|three)?",
    r"^\s*mathematics\s*$",
    r"^\s*maths?\s*$",
    r"subject\s*:?\s*math",
    r"\bmathematics\b",
    r"\bmaths?\b",
]

# Anchor: the section header itself (used to find the boundary lines)
_SECTION_ANCHOR = re.compile(
    r"^(?:#{1,4}\s*)?(?:"
    r"(?:section|part)[\s\-–:]*(?:\d+|i{1,3}|iv|v)[^\n]*(?:physics|chemistry|mathematics|maths?)"
    r"|(?:physics|chemistry|mathematics|maths?)\s*(?:\(section|part)?[\s\-–:\d]*\)?"
    r")\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class SectionBounds(NamedTuple):
    subject: str       # "physics" | "chemistry" | "math"
    start: int         # char index in text where this section begins
    header_line: str   # the line that triggered the match


def _find_section_starts(text: str) -> list[SectionBounds]:
    """
    Scan text line-by-line for section headers.  Return list of (subject, start_index)
    sorted by position.  Only the FIRST match for each subject is recorded.
    """
    found: dict[str, SectionBounds] = {}
    lines = text.split("\n")
    pos = 0
    for line in lines:
        line_start = pos
        pos += len(line) + 1  # +1 for the newline
        stripped = line.strip()
        if not stripped or len(stripped) > 120:
            continue
        low = stripped.lower()

        def _matches(patterns: list[str]) -> bool:
            return any(re.search(p, low, re.IGNORECASE) for p in patterns)

        if "physics" not in found and _matches(_PHY_PATTERNS):
            found["physics"] = SectionBounds("physics", line_start, stripped)
        elif "chemistry" not in found and _matches(_CHEM_PATTERNS):
            found["chemistry"] = SectionBounds("chemistry", line_start, stripped)
        elif "math" not in found and _matches(_MATH_PATTERNS):
            found["math"] = SectionBounds("math", line_start, stripped)

        if len(found) == 3:
            break

    return sorted(found.values(), key=lambda b: b.start)


def _slice_sections(text: str, bounds: list[SectionBounds]) -> dict[str, str]:
    """Given section start positions, slice the text into subject chunks."""
    result: dict[str, str] = {"physics": "", "chemistry": "", "math": "", "preamble": ""}

    if not bounds:
        return result

    # Preamble: everything before the first section
    result["preamble"] = text[: bounds[0].start].strip()

    for i, bound in enumerate(bounds):
        end = bounds[i + 1].start if i + 1 < len(bounds) else len(text)
        result[bound.subject] = text[bound.start:end].strip()

    return result


def _llm_split(
    text: str,
    *,
    client,
    provider: str,
    model: str,
) -> dict[str, str]:
    """
    Fallback: ask the LLM to identify which page markers (<!-- page: N -->)
    belong to each subject section.  Returns the same dict shape as _slice_sections.
    """
    # Build a compact index of page markers + first line of content
    page_index_lines: list[str] = []
    for m in re.finditer(r"(<!-- page: (\d+) -->)\s*\n?([^\n]{0,80})", text):
        page_index_lines.append(f"Page {m.group(2)}: {m.group(3)[:60]}")

    page_index = "\n".join(page_index_lines[:80])  # cap to first 80 pages

    prompt = f"""\
Below is an index of page markers from a JEE Advanced question paper PDF.
Each line shows the page number and first line of content on that page.

PAGE INDEX:
{page_index}

Task: Identify the FIRST page number where each subject section starts.
Return ONLY a JSON object like this (no extra text):
{{
  "physics_start_page": 5,
  "chemistry_start_page": 18,
  "math_start_page": 31
}}
If a section is not found, use null for that value.
"""

    try:
        if provider == "gemini":
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={
                    "temperature": 0.0,
                    "max_output_tokens": 512,
                    "thinking_config": {"thinking_budget": 0},
                },
            )
            raw = response.text.strip()
        else:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=256,
            )
            raw = response.choices[0].message.content.strip()

        import json
        # Strip code fences if present
        raw = re.sub(r"^```[a-z]*\n?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
        pages = json.loads(raw)
    except Exception as e:
        logger.warning("LLM section split failed: %s", e)
        return {"physics": "", "chemistry": "", "math": "", "preamble": ""}

    def _extract_from_page(start_page: int | None, end_page: int | None) -> str:
        if start_page is None:
            return ""
        start_pat = re.compile(rf"<!-- page: {start_page} -->")
        m_start = start_pat.search(text)
        if not m_start:
            return ""
        if end_page:
            end_pat = re.compile(rf"<!-- page: {end_page} -->")
            m_end = end_pat.search(text, m_start.start())
            end_idx = m_end.start() if m_end else len(text)
        else:
            end_idx = len(text)
        return text[m_start.start():end_idx].strip()

    phy_start = pages.get("physics_start_page")
    chem_start = pages.get("chemistry_start_page")
    math_start = pages.get("math_start_page")

    # Sort valid starts to compute end boundaries
    ordered = sorted(
        [(p, s) for p, s in [("physics", phy_start), ("chemistry", chem_start), ("math", math_start)]
         if s is not None],
        key=lambda x: x[1],
    )

    result: dict[str, str] = {"physics": "", "chemistry": "", "math": "", "preamble": ""}
    for i, (subject, start_page) in enumerate(ordered):
        end_page = ordered[i + 1][1] if i + 1 < len(ordered) else None
        result[subject] = _extract_from_page(start_page, end_page)

    if ordered:
        preamble_end = ordered[0][1]
        preamble_pat = re.compile(rf"<!-- page: {preamble_end} -->")
        m_pre = preamble_pat.search(text)
        if m_pre:
            result["preamble"] = text[: m_pre.start()].strip()

    return result


def split_paper(
    text: str,
    *,
    client=None,
    provider: str = "gemini",
    model: str = "gemini-flash-latest",
) -> dict[str, str]:
    """
    Split a raw Markdown paper into subject sections.

    Parameters
    ----------
    text : str
        Full Markdown text of the paper (with <!-- page: N --> markers).
    client : optional
        LLM client (Gemini / OpenAI-compatible).  Required if regex split fails.
    provider, model : str
        LLM provider and model name for the fallback LLM call.

    Returns
    -------
    dict with keys: "physics", "chemistry", "math", "preamble"
    """
    bounds = _find_section_starts(text)
    found_subjects = {b.subject for b in bounds}

    if found_subjects >= {"physics", "chemistry", "math"}:
        logger.info(
            "Section split via regex: %s",
            {b.subject: b.header_line for b in bounds},
        )
        return _slice_sections(text, bounds)

    logger.info(
        "Regex split found only %s — falling back to LLM split", found_subjects
    )
    if client is None:
        logger.warning("No LLM client provided; returning empty sections for missing subjects")
        result = _slice_sections(text, bounds)
        return result

    return _llm_split(text, client=client, provider=provider, model=model)
