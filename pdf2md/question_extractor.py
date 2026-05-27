"""
question_extractor.py — Extract structured questions from a subject section
of a JEE Advanced paper using an LLM.

For each subject chunk (output of section_splitter), the LLM is asked to:
  1. Fix all LaTeX / chemistry formatting (reusing the subject-specific system prompt)
  2. Identify individual questions and return them as structured JSON

Output: list of question dicts with fields:
    {
        "question_number": int,
        "type": "mcq_single" | "mcq_multiple" | "integer" | "numerical"
                | "matrix_match" | "paragraph",
        "paragraph_context": str | None,   # for paragraph-based questions
        "text": str,                       # question body in Markdown+LaTeX
        "options": {"A": ..., "B": ..., "C": ..., "D": ...} | None,
                   For matrix_match: {"List-I": "...", "List-II": "..."}
        "answer": str | list | int | None, # "A", ["A","C"], 42, etc.
        "solution": str | None,
        "marks": str | None,               # e.g. "+3/-1", "+4/0"
        "section_label": str | None,       # e.g. "Section 1", "Part A"
        "has_figure": bool,                # question references a diagram/figure
        "source_pages": list[int] | None,  # page numbers in original PDF
    }
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any

logger = logging.getLogger("pdf2md.question_extractor")

# Keywords that indicate a figure/diagram is referenced
_FIGURE_KEYWORDS = [
    "shown in the figure", "shown below", "shown above", "as shown",
    "figure shows", "refer to figure", "in the figure", "see figure",
    "shown in fig", "the figure", "the diagram", "the graph",
    "the circuit", "the plot", "the image", "the table",
    "figure below", "figure above", "attached figure",
    "structural formula", "reaction scheme", "shown alongside",
    "the following figure", "the following diagram",
]

# ---------------------------------------------------------------------------
# Subject-specific extraction system prompts
# ---------------------------------------------------------------------------

_COMMON_RULES = """
CRITICAL RULES — READ CAREFULLY:
1. You MUST extract EVERY question in the text. Do NOT skip, truncate, or stop early.
   If there are 17 questions, return 17 objects. Count them before returning.
2. Return ONLY a valid JSON array. No preamble, no trailing text, no markdown fences.
3. JSON ESCAPING: Always use double backslash (\\\\) for LaTeX commands in JSON strings.
   CORRECT: "text": "$\\\\frac{1}{2}$", "$\\\\text{Fe}$", "$\\\\theta$"
   WRONG:   "text": "$\\frac{1}{2}$"  ← single backslash breaks JSON parsing
4. For the "has_figure" field: set to true if the question mentions a figure, diagram,
   graph, circuit, table, structural formula, or "as shown". Otherwise false.
5. For matrix_match (Match the Column) questions: use "List-I" and "List-II" as option keys.
   ALL List-II items (P, Q, R, S, T) must be inside the "List-II" string, newline-separated.
   Example: "options": {"List-I": "(P) ...\\n(Q) ...\\n(R) ...\\n(S) ...",
                        "List-II": "(1) ...\\n(2) ...\\n(3) ...\\n(4) ...\\n(5) ..."}
   The A/B/C/D answer choices (which mapping is correct) go in the "answer" field.
   ALWAYS include the "answer" field (A/B/C/D) for matrix_match — never leave it null
   unless it is truly absent from the source text.
6. For integer/numerical questions with no options, set "options" to null.
7. If answer is not given in the text, set "answer" to null.
8. If solution is not given, set "solution" to null.
9. The "text" field must contain ONLY the question stem. Do NOT copy the (A)/(B)/(C)/(D)
   option text into "text". Options belong only in the "options" object.
10. Always extract "section_label" from section headers (e.g. "SECTION 1", "SECTION-2",
    "Part A"). Also extract "marks" from mark-scheme info near the section header
    (e.g. "+4/-2", "+3/-1", "+4/0"). If not shown, infer from context clues.

QUESTION TYPES:
- "mcq_single"   : Single correct answer MCQ (exactly one of A/B/C/D)
- "mcq_multiple" : Multiple correct answers MCQ (one or more of A/B/C/D correct)
- "integer"      : NON-NEGATIVE INTEGER answer (whole number, no decimals, 0-9 or larger)
- "numerical"    : Decimal numerical answer typed on a virtual keypad, no options
- "matrix_match" : Match the column — List-I matched to List-II; A/B/C/D are matching choices
- "paragraph"    : Passage-based question; include the passage in "paragraph_context"

NOTE on integer vs numerical: "integer" = JEE section where answer must be a non-negative
whole number (common label: "NON-NEGATIVE INTEGER"). "numerical" = section where answer
can be a decimal (common label: "NUMERICAL VALUE" or keypad-entry). When in doubt and the
answer is a whole number with no decimals, use "integer".
"""

_EXTRACT_SYSTEM_PROMPT_PHYSICS = """\
You are a JEE Advanced question paper parser specializing in Physics. You receive a chunk \
of a physics section extracted via OCR. Your job is:
  1. Fix all LaTeX formatting (equations, symbols, vectors, units).
  2. Extract EVERY question as a structured JSON object.

LATEX FORMATTING RULES (physics):
- All math in $...$ (inline) or $$...$$ (display).
- Vectors: \\vec{a}, \\hat{i}, \\hat{j}, \\hat{k}, \\overrightarrow{OA}
- Units in \\text{}: $5\\,\\text{m/s}$, $9.8\\,\\text{m/s}^2$
- Fix garbled OCR: "sin 0" -> $\\sin\\theta$, "cos 0" -> $\\cos\\theta$
- Greek letters: theta, phi, omega, alpha, beta -> proper LaTeX

OUTPUT FORMAT (return a JSON array and NOTHING else):
[
  {
    "question_number": 1,
    "type": "mcq_single",
    "section_label": "SECTION 1",
    "paragraph_context": null,
    "has_figure": false,
    "text": "A particle moves with acceleration $a = 2\\\\,\\\\text{m/s}^2$...",
    "options": {"A": "$v = 10\\\\,\\\\text{m/s}$", "B": "...", "C": "...", "D": "..."},
    "answer": "B",
    "solution": null,
    "marks": "+3/-1"
  }
]

For a matrix_match example:
  "type": "matrix_match",
  "options": {
    "List-I": "(P) Statement P...\\n(Q) Statement Q...\\n(R) Statement R...\\n(S) Statement S...",
    "List-II": "(1) Value 1\\n(2) Value 2\\n(3) Value 3\\n(4) Value 4\\n(5) Value 5"
  },
  "answer": "A"
""" + _COMMON_RULES

_EXTRACT_SYSTEM_PROMPT_CHEMISTRY = """\
You are a JEE Advanced question paper parser specializing in Chemistry. You receive a chunk \
of a chemistry section extracted via OCR. Your job is:
  1. Fix all LaTeX and chemistry formatting (formulas, ions, reactions, equations).
  2. Extract EVERY question as a structured JSON object.

LATEX/CHEMISTRY FORMATTING RULES:
- Chemical formulas: $\\text{H}_2\\text{O}$, $\\text{Fe}^{3+}$, $\\text{SO}_4^{2-}$
- Reaction equations in $$...$$: $$\\text{A} \\rightarrow \\text{B} + \\text{C}$$
- Equilibrium: $\\rightleftharpoons$
- DeltaH -> $\\Delta H$, Kp -> $K_p$, E0 -> $E^\\circ$
- State symbols as plain text: (s), (l), (g), (aq)
- Electronic config: $1s^2 2s^2 2p^6$, hybridization: $sp^3$, $sp^2$
- Coordination: $[\\text{Co}(\\text{NH}_3)_6]^{3+}$
- Organic reactions: use \\xrightarrow{condition} for reaction arrows with conditions

IMPORTANT FOR MATCH-THE-COLUMN (very common in JEE Chemistry):
- Questions with "List-I / List-II" or "Column-I / Column-II" or "Match the following"
  MUST be typed as "matrix_match".
- Extract List-I entries (P, Q, R, S) and List-II entries (1, 2, 3, 4, 5) into the
  "options" field with keys "List-I" and "List-II".
- The A/B/C/D multiple-choice options that specify the correct matching go in "answer".
- If List content is not present (image-based), set options to
  {"List-I": "[figure - not extractable]", "List-II": "[figure - not extractable]"}
  and set "has_figure" to true.

OUTPUT FORMAT (return a JSON array and NOTHING else):
[
  {
    "question_number": 1,
    "type": "mcq_single",
    "section_label": "SECTION 1",
    "paragraph_context": null,
    "has_figure": false,
    "text": "The hybridization of the central atom in $\\\\text{SF}_4$ is...",
    "options": {"A": "$sp^3$", "B": "$sp^3d$", "C": "$sp^2$", "D": "$sp^3d^2$"},
    "answer": "B",
    "solution": null,
    "marks": "+3/-1"
  },
  {
    "question_number": 14,
    "type": "matrix_match",
    "section_label": "SECTION 4",
    "paragraph_context": null,
    "has_figure": false,
    "text": "Match List-I with List-II...",
    "options": {
      "List-I": "(P) $\\\\text{KCl}$ + $\\\\text{AgNO}_3$\\n(Q) ...\\n(R) ...\\n(S) ...",
      "List-II": "(1) Graph type 1\\n(2) ...\\n(3) ...\\n(4) ...\\n(5) ..."
    },
    "answer": "A",
    "solution": null,
    "marks": "+3/0/-1"
  }
]
""" + _COMMON_RULES

_EXTRACT_SYSTEM_PROMPT_MATH = """\
You are a JEE Advanced question paper parser specializing in Mathematics. You receive a chunk \
of a math section extracted via OCR. Your job is:
  1. Fix all LaTeX formatting (equations, symbols, fractions, integrals, etc.).
  2. Extract EVERY question as a structured JSON object.

LATEX FORMATTING RULES (math):
- All math in $...$ (inline) or $$...$$ (display). No bare Unicode math.
- Fractions: $\\frac{a}{b}$, integrals: $\\int_0^\\pi$, limits: $\\lim_{x\\to 0}$
- Fix garbled OCR: x* -> $x^2$, ¥ -> $\\sqrt{}$, sin 0 -> $\\sin\\theta$
- Vectors: $\\vec{a}$, $\\hat{i}$, complex numbers: $z = a+ib$
- Matrices in $$\\begin{pmatrix}...\end{pmatrix}$$

IMPORTANT FOR MATCH-THE-COLUMN:
- Questions with "List-I / List-II" MUST be typed as "matrix_match".
- Put List-I content and List-II content into "options" with keys "List-I" and "List-II".

OUTPUT FORMAT (return a JSON array and NOTHING else):
[
  {
    "question_number": 1,
    "type": "mcq_single",
    "section_label": "SECTION 1",
    "paragraph_context": null,
    "has_figure": false,
    "text": "If $f(x) = \\\\sin x + \\\\cos x$, then $f'(\\\\pi/4)$ equals...",
    "options": {"A": "$0$", "B": "$1$", "C": "$\\\\sqrt{2}$", "D": "$-\\\\sqrt{2}$"},
    "answer": "A",
    "solution": null,
    "marks": "+3/-1"
  }
]
""" + _COMMON_RULES

_SYSTEM_PROMPTS = {
    "physics": _EXTRACT_SYSTEM_PROMPT_PHYSICS,
    "chemistry": _EXTRACT_SYSTEM_PROMPT_CHEMISTRY,
    "math": _EXTRACT_SYSTEM_PROMPT_MATH,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fix_latex_escapes(raw: str) -> str:
    r"""
    Fix LaTeX backslash sequences in LLM JSON output.

    LLMs frequently emit LaTeX commands with a single backslash (e.g. \frac, \text, \alpha)
    inside JSON strings without proper escaping. In JSON, only the sequences \", \\, \/,
    \b, \f, \n, \r, \t, \uXXXX are valid. All other \X cause either a JSONDecodeError
    (invalid escape) or silent data corruption (\t->tab, \b->backspace, \f->form feed).

    Strategy: for every single-backslash sequence \X (not preceded by another backslash):
    - If X is in the safe-to-leave-alone set (", \, /, u, n, r): leave it.
    - If X is a control-escape char (b, f, t) AND followed by more letters (looks like a
      LaTeX command like \text, \beta, \frac): double the backslash to \\X.
    - All other \X (invalid JSON escape or ambiguous): double it.
    """
    # JSON escapes that should NOT be touched (they are correct/intentional)
    _safe = frozenset('"\\/' )
    _unicode_esc = frozenset('u')
    _genuine_ctrl = frozenset('nr')     # \n, \r are almost never LaTeX command starts
    _ambig_ctrl = frozenset('bft')      # \b, \f, \t clash with LaTeX \beta, \frac, \text

    def _replacer(m: re.Match) -> str:
        char = m.group(1)
        if char in _safe or char in _unicode_esc or char in _genuine_ctrl:
            return m.group(0)           # Leave genuine JSON escapes alone
        if char in _ambig_ctrl:
            # Double only if followed by a letter (indicates it's a LaTeX command)
            pos_after = m.end()
            if pos_after < len(raw) and raw[pos_after].isalpha():
                return '\\\\' + char   # LaTeX command: \text{}, \beta, \frac{} etc.
            return m.group(0)           # Genuine control char (tab, backspace, form-feed)
        # All other \X — invalid JSON escape; must double to produce correct LaTeX
        return '\\\\' + char

    # Match \X where X is any non-backslash char, NOT preceded by \
    return re.sub(r'(?<!\\)\\([^\\])', _replacer, raw)


def _fix_extracted_strings(obj: Any) -> Any:
    """Walk a parsed JSON structure and fix any remaining LaTeX/OCR artifacts in strings."""
    if isinstance(obj, str):
        # Fix ¥ that wasn't converted to \sqrt by the LLM
        obj = re.sub(r'¥\s*(\{[^}]*\}|\d+)', r'\\sqrt{\1}', obj)
        obj = re.sub(r'¥(?=[a-zA-Z0-9(])', r'\\sqrt', obj)
        # Fix tab characters that are clearly remnants of \text (preceded by $, {, or space)
        obj = re.sub(r'\t(?=ext\{)', r'\\t', obj)
        obj = re.sub(r'\t(?=heta\b)', r'\\t', obj)
        obj = re.sub(r'\t(?=au\b)', r'\\t', obj)
        obj = re.sub(r'\t(?=imes\b)', r'\\t', obj)
        obj = re.sub(r'\t(?=op\b)', r'\\t', obj)
        obj = re.sub(r'\t(?=ilde\{)', r'\\t', obj)
        # Fix \x08 (backspace = \b) that are remnants of \beta, \begin, etc.
        obj = re.sub(r'\x08(?=eta\b)', r'\\b', obj)
        obj = re.sub(r'\x08(?=egin\b)', r'\\b', obj)
        obj = re.sub(r'\x08(?=ar\{)', r'\\b', obj)
        # Fix \x0c (form feed = \f) that are remnants of \frac, \forall
        obj = re.sub(r'\x0c(?=rac\{)', r'\\f', obj)
        obj = re.sub(r'\x0c(?=orall\b)', r'\\f', obj)
        return obj
    if isinstance(obj, dict):
        return {k: _fix_extracted_strings(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fix_extracted_strings(item) for item in obj]
    return obj


def _parse_json_response(raw: str) -> list[dict[str, Any]]:
    """Parse LLM response into a list of question dicts. Tolerates minor formatting issues."""
    # Strip <think>...</think> reasoning blocks (MiniMax and other chain-of-thought models)
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    # Strip markdown code fences
    cleaned = re.sub(r"^```[a-z]*\n?|```\s*$", "", cleaned, flags=re.MULTILINE).strip()
    # Fix LaTeX escape sequences that clash with JSON (e.g. \text → \\text before parsing)
    cleaned = _fix_latex_escapes(cleaned)
    # Extract JSON array (sometimes LLM adds preamble text)
    array_match = re.search(r"\[[\s\S]*\]", cleaned)
    if array_match:
        cleaned = array_match.group(0)
    try:
        result = json.loads(cleaned)
        result = _fix_extracted_strings(result)
        if isinstance(result, list):
            return result
        logger.warning("LLM returned non-list JSON (%s)", type(result))
        return []
    except json.JSONDecodeError as e:
        logger.warning("JSON parse error: %s — attempting repair", e)
        # Try to extract individual objects as fallback
        objects = re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)?\}", cleaned, re.DOTALL)
        results = []
        for obj_str in objects:
            try:
                parsed = json.loads(obj_str)
                results.append(_fix_extracted_strings(parsed))
            except Exception:
                pass
        if results:
            logger.info("Recovered %d question objects via fallback parsing", len(results))
            results = [r for r in results if r.get("text") or r.get("question_number")]
            return results
        logger.error("Could not parse LLM JSON response")
        return []


def _count_questions_in_text(text: str) -> int:
    """Count the number of questions visible in the raw section text."""
    # Count explicit "Q. N" or "N." patterns at the start of lines
    q_markers = re.findall(r"(?:^|\n)\s*Q\.?\s*\d+\b", text)
    if q_markers:
        return len(q_markers)
    # Fallback: count bold question-number patterns
    numbered = re.findall(r"(?:^|\n)\s*\d+\.\s+\S", text)
    return len(numbered)


def _detect_figures(text: str) -> bool:
    """Return True if the question text references a figure or diagram."""
    low = text.lower()
    return any(kw in low for kw in _FIGURE_KEYWORDS)


def _extract_source_pages(chunk: str) -> list[int]:
    """Extract page numbers from <!-- page: N --> markers in a chunk."""
    return [int(m) for m in re.findall(r"<!-- page: (\d+) -->", chunk)]


def _chunk_text(text: str, max_chars: int = 6000) -> list[str]:
    """
    Split a subject section into chunks small enough to send to the LLM.
    Splits on page markers first, then on question boundaries, respecting max_chars.
    """
    # Try to split on page markers first
    parts = re.split(r"(<!-- page: \d+ -->)", text)
    chunks: list[str] = []
    current = ""
    for part in parts:
        if len(current) + len(part) > max_chars and current:
            chunks.append(current.strip())
            current = part
        else:
            current += part
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _merge_dedup_questions(
    questions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Deduplicate by question_number + section_label.
    When the same question appears from overlapping chunks, keep the richer one.
    """
    seen: dict[tuple, dict[str, Any]] = {}
    for q in questions:
        key = (q.get("question_number"), q.get("section_label") or "")
        if key not in seen:
            seen[key] = q
        else:
            # Keep whichever has more non-null fields
            existing = seen[key]
            existing_score = sum(1 for v in existing.values() if v is not None and v != "")
            new_score = sum(1 for v in q.values() if v is not None and v != "")
            if new_score > existing_score:
                seen[key] = q
    return list(seen.values())


# ---------------------------------------------------------------------------
# Main extraction function
# ---------------------------------------------------------------------------

def extract_questions(
    subject_text: str,
    subject: str,
    *,
    client,
    provider: str = "gemini",
    model: str = "gemini-flash-latest",
    paper_meta: dict[str, Any] | None = None,
    cache: dict[str, Any] | None = None,
    max_retries: int = 3,
    rate_limit_delay: float = 1.5,
) -> list[dict[str, Any]]:
    """
    Extract structured questions from a subject section text.

    Parameters
    ----------
    subject_text : str
        Raw/partially-formatted Markdown text for one subject section.
    subject : str
        "physics" | "chemistry" | "math"
    client : LLM client (Gemini or OpenAI-compatible)
    provider, model : str
    paper_meta : dict
        Metadata about the paper (year, paper number, etc.) to attach to each question.
        Should include "source_pdf" for image backtracking.
    cache : dict | None
        Optional in-memory cache keyed by chunk hash; mutated in place.
    max_retries : int
    rate_limit_delay : float

    Returns
    -------
    List of question dicts, each with paper_meta merged in.
    """
    if not subject_text.strip():
        logger.warning("Empty %s section — skipping", subject)
        return []

    system_prompt = _SYSTEM_PROMPTS.get(subject, _EXTRACT_SYSTEM_PROMPT_PHYSICS)
    chunks = _chunk_text(subject_text)
    logger.info("Extracting %s questions from %d chunk(s)", subject, len(chunks))

    # Expected question count (for validation)
    expected_count = _count_questions_in_text(subject_text)
    if expected_count:
        logger.info("Expected ~%d %s questions based on text markers", expected_count, subject)

    all_questions: list[dict[str, Any]] = []
    if cache is None:
        cache = {}

    for chunk_idx, chunk in enumerate(chunks):
        chunk_key = f"{subject}_chunk_{chunk_idx}_{hashlib.md5(chunk.encode('utf-8', errors='replace')).hexdigest()[:12]}"
        chunk_pages = _extract_source_pages(chunk)

        if chunk_key in cache:
            logger.info("[%s chunk %d] Using cached extraction", subject, chunk_idx)
            cached_qs = cache[chunk_key]
            # Backfill source_pages if missing (old cache)
            if chunk_pages:
                for q in cached_qs:
                    if not q.get("source_pages"):
                        q["source_pages"] = chunk_pages
            all_questions.extend(cached_qs)
            continue

        logger.info("[%s chunk %d/%d] Calling LLM for question extraction", subject, chunk_idx + 1, len(chunks))

        # Count expected questions in this chunk for validation
        chunk_expected = _count_questions_in_text(chunk)

        user_prompt = (
            f"Extract ALL questions from the following {subject} section chunk "
            f"of a JEE Advanced paper.\n"
            + (f"There should be approximately {chunk_expected} question(s) in this chunk. "
               f"Make sure to include all of them.\n" if chunk_expected else "")
            + "Return a JSON array of question objects as specified. "
            "Do NOT stop early or truncate the output.\n\n"
            f"SECTION TEXT:\n{chunk}\n\nJSON ARRAY:"
        )

        questions: list[dict[str, Any]] = []
        for attempt in range(max_retries + 1):
            try:
                if provider == "gemini":
                    response = client.models.generate_content(
                        model=model,
                        contents=user_prompt,
                        config={
                            "system_instruction": system_prompt,
                            "temperature": 0.1,
                            "max_output_tokens": 16384,
                            # Disable thinking so all tokens go to JSON output
                            "thinking_config": {"thinking_budget": 0},
                        },
                    )
                    raw = response.text.strip()
                else:
                    response = client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        temperature=0.1,
                        max_tokens=16384,
                    )
                    raw = response.choices[0].message.content.strip()

                questions = _parse_json_response(raw)

                if not questions:
                    logger.warning("[%s chunk %d] No questions parsed (attempt %d)", subject, chunk_idx, attempt + 1)
                    if attempt < max_retries:
                        time.sleep(10)
                    continue

                # Validation: if we got far fewer questions than expected, warn
                if chunk_expected and len(questions) < chunk_expected * 0.6:
                    logger.warning(
                        "[%s chunk %d] Got %d questions but expected ~%d — possible truncation",
                        subject, chunk_idx, len(questions), chunk_expected,
                    )

                break

            except Exception as e:
                err = str(e).lower()
                if any(x in err for x in ["429", "rate", "resource_exhausted", "timeout", "server disconnected"]):
                    wait = 30 * (2 ** attempt)
                    if attempt < max_retries:
                        logger.info("Rate limit / network error, retrying in %ds...", wait)
                        time.sleep(wait)
                        continue
                logger.warning("[%s chunk %d] LLM error: %s", subject, chunk_idx, e)
                break

        if questions:
            meta = paper_meta or {}
            for q in questions:
                q["subject"] = subject
                # Always apply filename-derived metadata
                if meta.get("year"):
                    q["year"] = meta["year"]
                else:
                    q.setdefault("year", None)
                if meta.get("paper"):
                    q["paper"] = meta["paper"]
                else:
                    q.setdefault("paper", None)
                q.setdefault("source_file", meta.get("source_file"))
                q.setdefault("source_pdf", meta.get("source_pdf"))

                # Source pages from this chunk
                if chunk_pages and not q.get("source_pages"):
                    q["source_pages"] = chunk_pages

                # Ensure has_figure is set (LLM may not always set it)
                if "has_figure" not in q:
                    q["has_figure"] = _detect_figures(q.get("text") or "")
                elif q.get("has_figure") is False:
                    # Double-check with keyword scan even if LLM said false
                    if _detect_figures(q.get("text") or ""):
                        q["has_figure"] = True

            cache[chunk_key] = questions
            all_questions.extend(questions)
            logger.info("[%s chunk %d] Extracted %d questions", subject, chunk_idx, len(questions))

        time.sleep(rate_limit_delay)

    # Deduplicate (questions can appear in overlapping chunks)
    all_questions = _merge_dedup_questions(all_questions)
    # Filter out completely malformed entries
    all_questions = [q for q in all_questions if q.get("text") or q.get("question_number")]

    logger.info("Total %s questions extracted: %d", subject, len(all_questions))
    if expected_count and len(all_questions) < expected_count * 0.7:
        logger.warning(
            "%s: extracted %d questions but expected ~%d — check PDF quality",
            subject, len(all_questions), expected_count,
        )

    return all_questions
