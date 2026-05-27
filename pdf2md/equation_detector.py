"""
equation_detector.py — Layer 1: Detect garbled equation blocks in Markdown output.

Scans the Markdown produced by the fast PyMuPDF pipeline and identifies
regions that are garbled equations / diagram artifacts.  Replaces them
with annotated placeholders that Layer 2 (LLM) can reconstruct.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger("pdf2md.equations")

# ─── Heuristic patterns ────────────────────────────────────────────────

# Equation number at end of line:  ... (4.6)  or  … (4.12)
_EQ_NUM = re.compile(r'\.\.\.\s*\(\d+\.\d+\)')

# Garbled math fragments commonly seen in PyMuPDF output
_GARBLED_FRAGMENTS = re.compile(
    r'(?:'
    r'41t|41r|4nr|4,r'         # garbled "4π"
    r'|µ[,.]'                   # garbled "μ₀"
    r'|\boc\b'                  # garbled "∝" (proportional to)
    r'|r\s*[\'²2]\b'           # r² or r'
    r'|/d[/l]'                  # garbled "dl"
    r'|\be\s*0\b'              # garbled "ε₀"
    r'|\bd[Bb]\b'              # dB (magnetic induction differential)
    r'|sin\s*0'                # garbled "sinθ"
    r'|cos\s*0'                # garbled "cosθ"
    r')',
    re.IGNORECASE,
)

# Diagram / figure artifact lines: short lines of dots, dashes, etc.
_ARTIFACT_LINE = re.compile(
    r'^[\s\.\-\,\'\"\|\\/\(\)\[\]\{\}\*\#\!\@\^\~\`\;\:\_\>\<\+\=\&\%\$]{1,40}$'
)

# Very short line that looks like an isolated math symbol or fragment
_SHORT_MATH = re.compile(r'^.{1,25}$')


@dataclass
class EquationRegion:
    """A detected garbled equation region."""
    start_line: int          # 0-indexed line number in the markdown
    end_line: int            # inclusive
    raw_text: str            # the garbled text
    equation_number: str     # e.g. "(4.6)" or ""
    context_before: str      # paragraph before
    context_after: str       # paragraph after
    confidence: float        # 0-1 detection confidence


def detect_equations(md_text: str) -> list[EquationRegion]:
    """
    Scan Markdown text and find regions that are likely garbled equations.

    Returns a list of EquationRegion objects sorted by line number.
    """
    lines = md_text.split('\n')
    regions: list[EquationRegion] = []
    i = 0

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Skip empty lines, page markers, headings
        if not stripped or stripped.startswith('<!-- page:') or stripped.startswith('#'):
            i += 1
            continue

        # Check if this line looks like an equation
        score = _score_equation_line(stripped)

        if score >= 2.0:
            # Found a likely equation — expand to capture multi-line equations
            start = i
            end = i

            # Look ahead for continuation (garbled equations often span 2-5 lines)
            while end + 1 < len(lines):
                next_line = lines[end + 1].strip()
                if not next_line:
                    # One blank line is OK (might be part of equation block)
                    if end + 2 < len(lines) and _score_equation_line(lines[end + 2].strip()) >= 1.5:
                        end += 2
                        continue
                    break
                if next_line.startswith('#') or next_line.startswith('<!-- page:'):
                    break
                next_score = _score_equation_line(next_line)
                if next_score >= 1.0:
                    end = end + 1
                else:
                    # Check if it's a very short artifact line
                    if len(next_line) < 15 and _ARTIFACT_LINE.match(next_line):
                        end = end + 1
                    else:
                        break

            # Extract the raw text
            raw_lines = [lines[j].strip() for j in range(start, end + 1) if lines[j].strip()]
            raw_text = '\n'.join(raw_lines)

            # Extract equation number if present
            eq_num_match = _EQ_NUM.search(raw_text)
            eq_num = eq_num_match.group(0).strip('. ') if eq_num_match else ""

            # Get context (1 paragraph above and below)
            ctx_before = _get_context(lines, start, direction=-1)
            ctx_after = _get_context(lines, end, direction=1)

            confidence = min(score / 5.0, 1.0)

            regions.append(EquationRegion(
                start_line=start,
                end_line=end,
                raw_text=raw_text,
                equation_number=eq_num,
                context_before=ctx_before,
                context_after=ctx_after,
                confidence=confidence,
            ))

            i = end + 1
        else:
            i += 1

    logger.info("Detected %d equation regions", len(regions))
    return regions


def _score_equation_line(line: str) -> float:
    """
    Score a line for likelihood of being a garbled equation.
    Higher score = more likely.
    """
    if not line:
        return 0.0

    score = 0.0

    # Equation number reference
    if _EQ_NUM.search(line):
        score += 3.0

    # Garbled math fragments
    garbled_matches = len(_GARBLED_FRAGMENTS.findall(line))
    score += garbled_matches * 1.0

    # High ratio of non-alpha chars (equations have lots of = + / ^ etc)
    if len(line) > 3:
        non_alpha = sum(1 for c in line if not c.isalpha() and c != ' ')
        ratio = non_alpha / len(line)
        if ratio > 0.5:
            score += 1.5
        elif ratio > 0.35:
            score += 0.5

    # Very short line with math-like content
    if len(line) < 30 and re.search(r'[=∝∞±×÷≈≠≤≥]', line):
        score += 1.5

    # Looks like a diagram artifact
    if _ARTIFACT_LINE.match(line) and len(line) < 30:
        score += 2.0

    # Contains fraction-like pattern (something / something)
    if re.search(r'\w\s*/\s*\w', line) and len(line) < 60:
        score += 0.5

    # Isolated short line between paragraphs
    if len(line) < 20:
        score += 0.3

    return score


def _get_context(lines: list[str], anchor: int, direction: int, max_chars: int = 300) -> str:
    """
    Grab surrounding paragraph text for context.
    direction: -1 for before, +1 for after.
    """
    collected = []
    i = anchor + direction

    while 0 <= i < len(lines):
        line = lines[i].strip()

        # Skip blanks and markers
        if not line or line.startswith('<!-- page:'):
            i += direction
            continue

        # Stop at headings
        if line.startswith('#'):
            break

        # Only collect body text (longer lines)
        if len(line) > 40:
            collected.append(line)
            if sum(len(c) for c in collected) >= max_chars:
                break

        i += direction

    if direction == -1:
        collected.reverse()

    return ' '.join(collected)[:max_chars]


def annotate_equations(md_text: str, regions: list[EquationRegion]) -> str:
    """
    Replace detected equation regions with annotated placeholders.

    Produces:
      <!-- EQUATION_START -->
      <!-- raw: "garbled text..." -->
      <!-- eq_num: "(4.6)" -->
      <!-- context_before: "paragraph text..." -->
      <!-- context_after: "paragraph text..." -->
      [EQUATION PLACEHOLDER]
      <!-- EQUATION_END -->
    """
    lines = md_text.split('\n')

    # Process regions in reverse order to preserve line numbers
    for region in sorted(regions, key=lambda r: r.start_line, reverse=True):
        # Build placeholder block
        raw_escaped = region.raw_text.replace('-->', '-- >')
        ctx_b = region.context_before.replace('-->', '-- >')
        ctx_a = region.context_after.replace('-->', '-- >')

        placeholder = [
            '<!-- EQUATION_START -->',
            f'<!-- raw: "{raw_escaped}" -->',
            f'<!-- eq_num: "{region.equation_number}" -->',
            f'<!-- context_before: "{ctx_b}" -->',
            f'<!-- context_after: "{ctx_a}" -->',
            '[EQUATION PLACEHOLDER]',
            '<!-- EQUATION_END -->',
        ]

        # Replace the lines
        lines[region.start_line:region.end_line + 1] = placeholder

    return '\n'.join(lines)
