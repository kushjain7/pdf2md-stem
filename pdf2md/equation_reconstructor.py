"""
equation_reconstructor.py — Reconstruct garbled equations using LLM API.

Takes Markdown pages from the PyMuPDF pipeline and asks an LLM to fix
all garbled equations in-place, converting them to proper LaTeX.

Supports: HuggingFace (default), NVIDIA NIM, and Gemini backends.
Provider is auto-detected from API key format.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time

logger = logging.getLogger("pdf2md.reconstructor")

_SYSTEM_PROMPT = """\
You are a LaTeX math typesetting expert. You receive pages from a JEE mathematics textbook \
extracted via OCR. Your only job is to return the COMPLETE page text with every piece of \
mathematics wrapped in proper LaTeX delimiters — without changing any prose.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 1 — WRAP ALL MATH. NO EXCEPTIONS.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Every mathematical expression MUST be inside $...$ (inline) or $$...$$ (display block).
This applies even when the expression already uses Unicode and looks "correct":

  x² + y² = r²             →  $x^2 + y^2 = r^2$
  √(a² + b²)               →  $\\sqrt{a^2 + b^2}$
  sin θ = 1/2               →  $\\sin\\theta = \\frac{1}{2}$
  slope = (y₂-y₁)/(x₂-x₁) →  $\\text{slope} = \\frac{y_2-y_1}{x_2-x_1}$
  e = √(1 - b²/a²)         →  $e = \\sqrt{1 - \\frac{b^2}{a^2}}$
  The area is πr²           →  The area is $\\pi r^2$
  If x ∈ ℝ and x > 0       →  If $x \\in \\mathbb{R}$ and $x > 0$
  ∫₀^π sin x dx = 2        →  $\\int_0^{\\pi} \\sin x\\, dx = 2$
  lim_{x→0} f(x)           →  $\\lim_{x \\to 0} f(x)$

Unicode math characters that ALWAYS need wrapping: ² ³ ⁴ ⁿ √ ∛ ∫ ∑ ∏ π θ α β γ δ ε λ μ σ τ φ ω
  ₀ ₁ ₂ ₙ ≤ ≥ ≠ ≈ ≡ ± × · ∝ ∞ ∠ ⊥ ∥ ∈ ∉ ⊂ ∪ ∩ ∅ ℝ ℤ ℚ ℂ ∀ ∃ ⇒ ⇔ ∂ ′

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 2 — DISPLAY vs INLINE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Use $$...$$ for equations that stand alone on their own line (display equations, key results).
- Use $...$ for math embedded within a sentence.
- Include equation labels inside the LaTeX: $$F = ma \\quad (4.6)$$
- Remove orphan label-only lines (e.g. "... (4.6)" on its own line after an equation is absorbed).

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 3 — CORRECT GARBLED OCR MATH
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- "sin 0" / "cos 0" / "tan 0"  →  sin θ, cos θ, tan θ (0 was OCR for θ)
- "41t", "4,r", "4nr"          →  4π
- "x*", "x?"                   →  x² (star/? was OCR superscript)
- "by'", "ay'"                 →  by², ay² (apostrophe was superscript 2)
- "@" between terms            →  × (multiplication)
- "¥"                          →  √
- "e 0", "e,"                  →  ε₀
- "oc" alone                   →  ∝
- "x'" in geometry context     →  x² (not x-prime)
- "#" in "Eliminating #"       →  β
- Fraction bars lost across lines — reconstruct as \\frac{num}{denom}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 4 — CLEANUP
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Remove lines that are only random dots, dashes, or meaningless symbols.
- Remove garbled headings that are just symbol noise.
- Keep ALL prose text exactly as-is (do not rephrase or summarize).

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 5 — VECTOR & 3D GEOMETRY NOTATION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
In OCR output from vector/3D geometry textbooks, vector arrows are garbled.
Reconstruct ALL of the following correctly:

VECTOR ARROWS (OCR reads → as "-+", "--+", "---+", "~", or just a lone line):
  "--+ a" or "-+ a" or "a --+"   →  \\vec{a}
  "--+ OA" or "OA --+"           →  \\overrightarrow{OA}  (two-letter points)
  Any single lowercase letter preceded/followed by "-+" or "~"  →  \\vec{letter}
  Example: "-+ -+ -+\na b c"  (stacked arrows)  →  $\\vec{a}$, $\\vec{b}$, $\\vec{c}$

UNIT VECTORS (i, j, k with hat):
  "i" / "j" / "k" when used as unit vectors in a vector expression →  \\hat{i}, \\hat{j}, \\hat{k}
  OCR often splits hat onto its own line as "A", "^", "/\\", "1\\", or "^":
    a line containing only "A" or "/\\" above "i j k" expressions = hat symbols
    These stray "A" or "/\\" lines should be REMOVED (the hat is absorbed into \\hat{}).
  Examples:
    "a1 i + a2 j + a3 k"  →  $a_1\\hat{i} + a_2\\hat{j} + a_3\\hat{k}$
    "xi + yj + zk"         →  $x\\hat{i} + y\\hat{j} + z\\hat{k}$
    Lone lines like "A  A  A" or "/\\ /\\ /\\" between math lines = DELETE these lines

SCALAR TRIPLE PRODUCT:
  "[a b c]" or "[ a b c ]"  →  $[\\vec{a}\\ \\vec{b}\\ \\vec{c}]$

DOT PRODUCT & CROSS PRODUCT:
  "a·b" / "a•b" / "a⊙b"   →  $\\vec{a} \\cdot \\vec{b}$
  "a×b" / "a⊗b" / "a @ b" →  $\\vec{a} \\times \\vec{b}$
  "a·(b × c)"              →  $\\vec{a} \\cdot (\\vec{b} \\times \\vec{c})$

MAGNITUDE / MODULUS:
  "|a|" when a is a vector  →  $|\\vec{a}|$
  "||a||"                   →  $\\|\\vec{a}\\|$

POSITION / DIRECTION:
  "a^" or "â" (unit vector) →  $\\hat{a}$
  "AB^" or position like r̂  →  $\\hat{r}$

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FINAL CHECK before outputting:
Does the output contain any bare Unicode math outside $...$ or $$...$$?
If yes — wrap it. Every ², √, π, θ, α, ∫, ∑, etc. that is part of a math expression
must be inside a LaTeX delimiter in the final output.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""


_CHEMISTRY_SYSTEM_PROMPT = """\
You are a LaTeX typesetting and chemistry formatting expert. You receive pages from a JEE \
chemistry question paper or textbook extracted via OCR. Your job is to return the COMPLETE \
page text with all mathematics AND chemistry notation correctly formatted in LaTeX — \
without changing any prose.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 1 — WRAP ALL MATH IN LaTeX. NO EXCEPTIONS.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Every mathematical expression MUST be inside $...$ (inline) or $$...$$ (display block).
This includes numbers with units, equilibrium constants, thermodynamic values, etc.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 2 — CHEMICAL FORMULAS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Chemical formulas use \\text{} for element symbols and subscripts/superscripts for numbers:

  H₂O, H2O      →  $\\text{H}_2\\text{O}$
  CO₂, CO2       →  $\\text{CO}_2$
  H₂SO₄         →  $\\text{H}_2\\text{SO}_4$
  C₆H₁₂O₆       →  $\\text{C}_6\\text{H}_{12}\\text{O}_6$
  NH₃            →  $\\text{NH}_3$
  CaCO₃          →  $\\text{CaCO}_3$
  KMnO₄          →  $\\text{KMnO}_4$
  K₂Cr₂O₇        →  $\\text{K}_2\\text{Cr}_2\\text{O}_7$

State symbols stay as plain text (not LaTeX): (s), (l), (g), (aq)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 3 — IONS AND CHARGES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Ion charges go as superscripts:

  Fe³⁺, Fe3+      →  $\\text{Fe}^{3+}$
  SO₄²⁻, SO42-    →  $\\text{SO}_4^{2-}$
  Ca²⁺            →  $\\text{Ca}^{2+}$
  Cl⁻             →  $\\text{Cl}^-$
  OH⁻             →  $\\text{OH}^-$
  NH₄⁺            →  $\\text{NH}_4^+$
  [Co(NH₃)₆]³⁺    →  $[\\text{Co}(\\text{NH}_3)_6]^{3+}$
  Oxidation state (III) in name stays as text: iron(III) chloride

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 4 — REACTION ARROWS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Reaction equations are display blocks. Arrows must use LaTeX:

  →  (forward)            →  $\\rightarrow$    or in display: $$...\\rightarrow...$$
  ⇌  (equilibrium)        →  $\\rightleftharpoons$
  ↔                        →  $\\leftrightarrow$
  Δ (heated)               →  \\xrightarrow{\\Delta} inside a display equation
  OCR artifacts "-->" or "=>" in reaction context → $\\rightarrow$
  OCR artifact "<=>" → $\\rightleftharpoons$

Full reaction example:
  2H₂ + O₂ → 2H₂O  →  $$2\\text{H}_2 + \\text{O}_2 \\rightarrow 2\\text{H}_2\\text{O}$$

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 5 — THERMODYNAMIC AND EQUILIBRIUM NOTATION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  ΔH, ΔG, ΔS         →  $\\Delta H$, $\\Delta G$, $\\Delta S$
  ΔH° or ΔH0         →  $\\Delta H^\\circ$
  ΔG°_rxn            →  $\\Delta G^\\circ_{\\text{rxn}}$
  E° or E0           →  $E^\\circ$
  Kₚ, Kp             →  $K_p$
  Kc, K_c            →  $K_c$
  Ka, Kₐ             →  $K_a$
  Kb                 →  $K_b$
  Ksp                →  $K_{sp}$
  Kw                 →  $K_w$
  pH, pOH, pKa       →  $\\text{pH}$, $\\text{pOH}$, $\\text{p}K_a$
  Concentrations: [X]  →  $[\\text{X}]$

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 6 — PHYSICAL CHEMISTRY EQUATIONS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Same rules as physics math — all equations in LaTeX:
  PV = nRT            →  $PV = nRT$
  Rate = k[A][B]      →  $\\text{Rate} = k[\\text{A}][\\text{B}]$
  λ = h/mv            →  $\\lambda = \\frac{h}{mv}$
  E = hν              →  $E = h\\nu$
  Eₙ = -13.6/n²  eV   →  $E_n = -\\frac{13.6}{n^2}$ eV

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 7 — ORGANIC CHEMISTRY
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- IUPAC names: keep as plain text (2-methylpropane, not LaTeX)
- Structural formulas described in text: keep as-is
- Functional groups in formulas: -OH, -COOH, -NH₂ →
    $\\text{-OH}$, $\\text{-COOH}$, $\\text{-NH}_2$
- Reaction conditions (above/below arrow) → \\xrightarrow{\\text{condition}}
  Example: CH₄ + Cl₂ →(hν) CH₃Cl + HCl
    → $$\\text{CH}_4 + \\text{Cl}_2 \\xrightarrow{h\\nu} \\text{CH}_3\\text{Cl} + \\text{HCl}$$
- Benzene ring: keep as "benzene" or C₆H₆ → $\\text{C}_6\\text{H}_6$
- Degree of unsaturation formula: (2C + 2 + N - H - X)/2 → wrap in $...$

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 8 — INORGANIC CHEMISTRY
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Coordination compounds: [Co(NH₃)₆]Cl₃ → $[\\text{Co}(\\text{NH}_3)_6]\\text{Cl}_3$
- Oxidation states: Cr⁶⁺ in K₂Cr₂O₇ → $\\text{Cr}^{6+}$
- Electronic configuration: 1s²2s²2p⁶ → $1s^2 2s^2 2p^6$
- Hybridization labels (sp³, sp²) → $sp^3$, $sp^2$

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RULE 9 — CLEANUP
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Remove lines that are only random dots, dashes, or meaningless symbols.
- Keep ALL prose text exactly as-is.
- Do not summarize or rephrase.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FINAL CHECK:
Does the output have bare chemical formulas or math outside $...$ / $$...$$?
If yes — wrap them. Every H₂O, Fe³⁺, ΔH, Kp, reaction equation must be in LaTeX.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""


def _detect_provider(api_key: str | None) -> str:
    """Auto-detect provider from API key format or use ollama as default."""
    if not api_key:
        return "ollama"
    if api_key.startswith("nvapi-"):
        return "nvidia"
    elif api_key.startswith("AIza"):
        return "gemini"
    elif api_key.startswith("hf_"):
        return "huggingface"
    elif api_key.startswith("sk-cp-") or api_key.startswith("sk-minimax"):
        return "minimax"
    elif api_key.startswith("sk-"):
        return "openai"
    else:
        return "huggingface"


def _post_process(text: str) -> str:
    """Clean up residual issues in LLM output."""
    lines = text.split('\n')
    cleaned = []

    for line in lines:
        stripped = line.strip()

        # Remove leaked prompt text
        if 'Output the complete fixed text' in stripped:
            continue
        if stripped == 'FIXED TEXT:' or stripped == 'PAGE TEXT:':
            continue

        # Remove orphan equation number lines (already in LaTeX blocks)
        if re.match(r'^\.{2,3}\s*\(\d+\.\d+\)\s*$', stripped):
            continue

        # Remove diagram artifact lines (mostly random punctuation)
        if len(stripped) > 5 and re.match(r"^[.\s,'\-\\/\:;_~*+@()!\[\]°®•{}|`\"#&]{5,}$", stripped):
            continue

        # Remove garbled headings at any level (##, ###, etc.)
        if re.match(r'^#{1,4}\s', stripped) and len(stripped) < 50:
            heading_text = re.sub(r'^#{1,4}\s*', '', stripped).strip()
            # If heading is mostly punctuation/garbled, or looks like equation fragment
            alpha_ratio = sum(1 for c in heading_text if c.isalpha()) / max(len(heading_text), 1)
            has_equation_chars = bool(re.search(r'[\^=+/\\{}]', heading_text))
            if (alpha_ratio < 0.3 and len(heading_text) > 3) or has_equation_chars:
                continue

        # Remove standalone figure reference lines (e.g. "Figure 1.13")
        if re.match(r'^Figure\s*\d+\.\d+\s*[()a-zA-Z]{0,3}$', stripped):
            continue

        # Remove very short garbled lines (1-4 chars of noise)
        if 0 < len(stripped) <= 4 and not stripped[0].isalpha() and '$' not in stripped:
            continue

        cleaned.append(line)

    # Remove excessive blank lines (3+ consecutive -> 2)
    result = '\n'.join(cleaned)
    result = re.sub(r'\n{4,}', '\n\n\n', result)

    # Collapse LLM repetition loops: if the same line repeats 4+ times in a row, keep only 1
    result = re.sub(r'(^.+$)(\n\1){3,}', r'\1', result, flags=re.MULTILINE)
    # Also collapse repeated display math blocks ($$...$$) that span multiple lines
    result = re.sub(r'(\$\$[^\$]+\$\$\n?)(\1){3,}', r'\1', result)

    return result.strip()


def _wrap_remaining_math(text: str) -> str:
    """
    Safety-net: wrap obvious unwrapped math that the LLM left as plain Unicode.

    This catches cases where the model returned Unicode math (x², √, π, etc.)
    without putting it in $...$ delimiters. We only wrap things we can identify
    with high confidence to avoid wrapping prose.
    """
    # Patterns to wrap as inline $...$
    # Each pattern must match a self-contained math token or short expression.
    # We skip lines already inside a math block.

    # --- whole-line display equation heuristic ---
    # A line that looks purely like a mathematical expression (no verb words,
    # mostly symbols / identifiers / ops) and is not already in $$...$$
    # We keep this conservative: only trigger when line has ≥2 math-unicode chars
    # and no common prose words.
    _PROSE_WORDS = re.compile(
        r'\b(the|a|an|and|or|is|are|for|if|then|where|we|have|can|let|'
        r'since|therefore|hence|note|from|to|be|all|each|such|that|with|'
        r'which|when|as|find|prove|show|given|solution|sol|example)\b',
        re.IGNORECASE
    )
    _DISPLAY_MATH_CHARS = re.compile(
        r'[²³⁴⁵⁶⁷⁸⁹⁰ⁿ√∛∫∑∏∂±×·÷∝∞∠⊥∥∈∉⊂⊃∪∩∅ℝℤℚℂ∀∃⇒⇔≤≥≠≈≡αβγδεζηθιλμνπρστφχψωΑΒΓΔΕΖΗΘΛΜΞΠΣΦΨΩ₀₁₂₃₄₅₆₇₈₉]'
    )

    def _is_already_in_math(line: str) -> bool:
        """Rough check: does this line start or sit inside a $...$ block?"""
        return bool(re.match(r'^\s*\$', line)) or line.count('$') >= 2

    def _process_line(line: str) -> str:
        stripped = line.strip()
        if not stripped:
            return line
        if _is_already_in_math(stripped):
            return line

        math_char_count = len(_DISPLAY_MATH_CHARS.findall(stripped))
        has_prose = bool(_PROSE_WORDS.search(stripped))

        # Wrap a standalone display line: lots of math chars, no prose words, not wrapped
        if math_char_count >= 3 and not has_prose and len(stripped) < 200:
            # Avoid wrapping things like "Fig. 1.3" or short labels
            alpha_chars = sum(1 for c in stripped if c.isalpha())
            alpha_ratio = alpha_chars / max(len(stripped), 1)
            # If more than half is letters it's probably prose
            if alpha_ratio < 0.55:
                return f"$${stripped}$$"

        return line

    # Apply line-by-line for display equations
    lines = text.split('\n')
    result_lines = [_process_line(ln) for ln in lines]
    text = '\n'.join(result_lines)

    # --- inline wrapping of isolated math tokens in prose lines ---
    # Wrap standalone superscript expressions like "x²" "y³" not already in $
    # Only when they appear between word boundaries.
    # We keep a narrow scope to avoid false positives.

    # Pattern: letter(s) immediately followed by unicode superscript(s) — not already in $
    # Replace only when not preceded/followed by $
    def _wrap_token(m: re.Match) -> str:
        # Don't wrap if inside existing $...$ (rough check on surrounding context)
        return f"${m.group(0)}$"

    # Wrap isolated superscript tokens: e.g. x², y², a³ (not already wrapped)
    # We'll do this conservatively: only when surrounded by spaces/punctuation
    text = re.sub(
        r'(?<![`$\\])(?<!\w)\b([a-zA-Z]{1,3}[²³⁴⁵⁶⁷⁸⁹⁰ⁿ]+)\b(?![`$])',
        lambda m: f"${m.group(1)}$",
        text
    )

    # Wrap isolated √ expressions: √x, √2, √(...)
    text = re.sub(
        r'(?<![`$\\])√(\d+|[a-zA-Z]|\([^)]{1,30}\))',
        lambda m: f"$\\sqrt{{{m.group(1)}}}" + "$",
        text
    )

    return text


def _validate_math_delimiters(text: str) -> bool:
    """Check that math blocks have balanced ( ) [ ] { }. Returns True if OK or no math, False if unbalanced."""
    # Extract content of $...$ and $$...$$ blocks
    math_blocks = re.findall(r'\$+\s*(.*?)\s*\$+', text, re.DOTALL)
    for block in math_blocks:
        for open_c, close_c in [('(', ')'), ('[', ']'), ('{', '}')]:
            if block.count(open_c) != block.count(close_c):
                return False
    return True


def reconstruct_page(
    page_text: str,
    *,
    client,
    provider: str = "huggingface",
    model: str = "Qwen/Qwen2.5-72B-Instruct",
    max_retries: int = 3,
    force: bool = False,
) -> str:
    """Reconstruct equations in a single page of Markdown text."""
    if not force and not _has_likely_equations(page_text):
        return page_text

    prompt = f"""\
Below is one page from a JEE mathematics textbook (OCR output). \
Return the COMPLETE page text with every piece of mathematics wrapped in LaTeX.

MANDATORY RULES:
1. Wrap ALL math in $...$ (inline) or $$...$$ (display). No exceptions.
2. This includes math that ALREADY looks clean (x², √, π, θ, sin, cos, etc.) — \
   convert it to proper LaTeX too: x² → $x^2$, √x → $\\sqrt{{x}}$, π → $\\pi$, θ → $\\theta$.
3. Fix garbled OCR math: "sin 0" → $\\sin\\theta$, "x*" → $x^2$, "¥" → $\\sqrt{{}}$, etc.
4. Use $$...$$ for standalone display equations; $...$ for inline math.
5. Keep ALL prose text word-for-word unchanged.
6. Remove artifact lines (random dots/dashes only).

PAGE TEXT:
{page_text}

COMPLETE FIXED TEXT (all math in $...$ or $$...$$):"""

    for attempt in range(max_retries + 1):
        try:
            if provider == "gemini":
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={
                        "system_instruction": _SYSTEM_PROMPT,
                        "temperature": 0.1,
                        "max_output_tokens": 16384,
                        "thinking_config": {"thinking_budget": 0},
                    },
                )
                result = response.text.strip()
            elif provider == "huggingface":
                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.1,
                    max_tokens=8192,
                )
                result = response.choices[0].message.content or ""
                result = result.strip()
            else:
                # Ollama, NVIDIA, MiniMax / other OpenAI-compatible
                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.1,
                    max_tokens=8192 if provider == "ollama" else 16384,
                )
                msg = response.choices[0].message
                result = msg.content or getattr(msg, 'reasoning_content', None) or ""
                result = result.strip()

            # Strip <think>...</think> reasoning blocks (MiniMax and other CoT models)
            result = re.sub(r"<think>.*?</think>", "", result, flags=re.DOTALL).strip()

            # Post-process to clean residual issues
            result = _post_process(result)

            # Safety net: wrap any obvious Unicode math the LLM left unwrapped
            result = _wrap_remaining_math(result)

            # Optional: validate math delimiter balance (log only; do not reject)
            if not _validate_math_delimiters(result):
                logger.debug("Math delimiter imbalance detected in reconstructed page (may still be acceptable)")

            # Sanity check: output too short → LLM truncated
            if len(result) < len(page_text) * 0.15:
                logger.warning("LLM output too short (%.0f%% of input), keeping original",
                               len(result) / len(page_text) * 100)
                return page_text

            # Sanity check: output WAY too long → likely repetition loop, keep original
            if len(result) > len(page_text) * 8:
                logger.warning("LLM output too long (%.0fx input) — likely repetition loop, keeping original",
                               len(result) / len(page_text))
                return page_text

            return result

        except Exception as e:
            error_str = str(e).lower()
            if any(x in error_str for x in ["429", "resource_exhausted", "rate", "402", "11001", "getaddrinfo failed", "timeout", "timed out", "server disconnected"]):
                wait_time = 30 * (2 ** attempt)
                if attempt < max_retries:
                    logger.info("Retriable error (rate limit / network), waiting %ds before retry %d/%d... (%s)",
                                wait_time, attempt + 1, max_retries, error_str[:100])
                    time.sleep(wait_time)
                    continue
                else:
                    logger.warning("Failed after %d retries — keeping original", max_retries)
                    return page_text
            else:
                logger.warning("Hard API error: %s — keeping original text", e)
                return page_text

    return page_text


def _has_likely_equations(text: str) -> bool:
    """Quick check if a page likely contains equations or math (garbled or clean).

    Used to decide whether to send the page to the LLM for LaTeX reconstruction.
    After OCR cleanup, many pages have "clean" math (Unicode ², √, etc.) that no longer
    match "garbled" patterns; we still want those pages reconstructed so math gets
    proper $...$ / $$...$$ wrapping.
    """
    # Strong indicators (garbled or structural) — a single match is sufficient
    strong = [
        r'\.\.\.\s*\(\d+\.\d+\)',     # orphan eq numbers like ...(4.3)
        r'41t|4,r|4nr|4rc',           # garbled 4pi
        r'µ[,.]',                       # garbled mu
        r'e\s*0|e,',                    # garbled epsilon_0
    ]
    for pat in strong:
        if re.search(pat, text):
            return True

    # Math-like content: Unicode math symbols or LaTeX — any one suggests equations
    math_like = [
        r'[²³√∫∑∏πθαβγδλμσω]',        # common Unicode math
        r'[∈∉⊂⊃∪∩∅ℕℤℚℝℂ≤≥≠≈×·∝∞]',   # sets, relations, symbols
        r'\\frac\s*\{',                 # LaTeX fraction
        r'\\[(\[]',                     # \( or \[
        r'\$\$',                        # display math
        r'\$[^$\n]{1,200}\$',          # inline math (non-greedy, bounded)
        r'[a-zA-Z]\s*=\s*[^\s=]',      # equation-like: x = 3, f(x) = ...
    ]
    for pat in math_like:
        if re.search(pat, text):
            return True

    # Medium indicators (garbled) — need >= 1 match (lowered from 2 so more pages qualify)
    medium = [
        r'\boc\b',                      # garbled proportional
        r'sin\s*0|cos\s*0|tan\s*0',     # garbled trig
        r'[=]\s*.*[/]\s*.*r\s*[\'2]',   # equation-like fragments
        r'[a-zA-Z]\^[a-zA-Z]{2,}',     # garbled superscript like Phj^ics
        r'\d+\s*x\s*10["\-\^]',        # scientific notation like 10^-5
        r'°C["\-]',                     # garbled degree symbols
        r'[A-Z][a-z]*\^',              # garbled words with caret
        r'\b[A-Z]{2,3}\s*=\s*[^\s]',   # inline equations like PV=, dQ=
        r'\bRT\b(?!\s*[a-z])',          # nRT, PV=nRT fragments
        r'\b[Yy]\s*=\s*.*stress',       # Young's modulus equations
        r'\bF\s*=\s*m\s*a\b',          # F=ma
    ]
    combined = '|'.join(medium)
    matches = re.findall(combined, text)
    return len(matches) >= 1


def reconstruct_equations(
    md_text: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    rate_limit_delay: float = 1.0,
    cache_file: str | None = None,
    reconstruct_all_pages: bool = False,
    output_file: str | None = None,
) -> str:
    """
    Reconstruct garbled equations in the full Markdown document.

    Parameters
    ----------
    md_text : str
        Full Markdown text with <!-- page: N --> markers.
    api_key : str | None
        API key. Falls back to HF_TOKEN, NVIDIA_API_KEY, or GEMINI_API_KEY env vars.
    model : str | None
        Model name. Auto-detected from provider if not set.
    rate_limit_delay : float
        Seconds between API calls.
    cache_file : str | None
        Path to JSON file to load/save page reconstructions.
    output_file : str | None
        If given, the output file is updated after every page so that progress is
        visible in real time and a crash does not discard completed work.
        The file always contains: reconstructed pages so far + original remaining pages.
    """
    key = (api_key
           or os.environ.get("GEMINI_API_KEY")
           or os.environ.get("OPENAI_API_KEY")
           or os.environ.get("MINIMAX_API_KEY")
           or os.environ.get("HF_TOKEN")
           or os.environ.get("NVIDIA_API_KEY"))

    provider = _detect_provider(key)

    if provider != "ollama" and not key:
        raise ValueError(
            "No API key. Pass --api-key or set OPENAI_API_KEY / GEMINI_API_KEY / MINIMAX_API_KEY env var."
        )

    cache = {}
    if cache_file and os.path.exists(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            logger.info("Loaded %d cached pages from %s", len(cache), cache_file)
        except Exception as e:
            logger.warning("Could not load cache: %s", e)

    # Default models per provider
    default_models = {
        "openai": "gpt-4o-mini",
        "minimax": "MiniMax-M2.5",
        "huggingface": "Qwen/Qwen2.5-72B-Instruct",
        "nvidia": "moonshotai/kimi-k2.5",
        "gemini": "gemini-flash-latest",
        "ollama": "qwen2.5-coder:7b",
    }
    use_model = model or default_models.get(provider, "gpt-4o-mini")

    # Create client
    if provider == "gemini":
        from google import genai
        client = genai.Client(
            api_key=key,
            http_options={"timeout": 60000},
        )
    elif provider == "huggingface":
        from huggingface_hub import InferenceClient
        client = InferenceClient(token=key)
    elif provider == "ollama":
        from openai import OpenAI
        client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")
    elif provider == "minimax":
        from openai import OpenAI
        base_url = os.environ.get("MINIMAX_BASE_URL", "https://api.minimax.io/v1")
        client = OpenAI(base_url=base_url, api_key=key)
    elif provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=key)
    else:
        from openai import OpenAI
        base_urls = {"nvidia": "https://integrate.api.nvidia.com/v1"}
        client = OpenAI(base_url=base_urls.get(provider, ""), api_key=key)

    logger.info("Using %s provider with model %s", provider, use_model)

    # Split document by page markers
    page_pattern = re.compile(r'(<!-- page: \d+ --\s*>)')
    parts = page_pattern.split(md_text)

    reconstructed_parts = []
    pages_processed = 0
    pages_with_equations = 0
    api_calls = 0

    i = 0
    while i < len(parts):
        part = parts[i]

        if page_pattern.match(part):
            marker = part
            page_text = parts[i + 1] if i + 1 < len(parts) else ""

            if reconstruct_all_pages or _has_likely_equations(page_text):
                pages_with_equations += 1
                page_num = re.search(r'\d+', marker).group()
                force_this_page = reconstruct_all_pages

                if page_num in cache:
                    logger.info("[Page %s] Using cached reconstruction", page_num)
                    fixed = cache[page_num]
                else:
                    api_calls += 1
                    logger.info("[Page %s] Reconstructing equations (API call #%d)%s",
                                page_num, api_calls, " (all-pages mode)" if force_this_page else "")

                    fixed = reconstruct_page(
                        page_text,
                        client=client,
                        provider=provider,
                        model=use_model,
                        force=force_this_page,
                    )
                    
                    if cache_file:
                        cache[page_num] = fixed
                        # Write back to cache immediately after each page
                        with open(cache_file, 'w', encoding='utf-8') as f:
                            json.dump(cache, f, ensure_ascii=False, indent=2)

                    time.sleep(rate_limit_delay)
                    
                reconstructed_parts.append(marker)
                reconstructed_parts.append(fixed)
            else:
                reconstructed_parts.append(marker)
                reconstructed_parts.append(page_text)

            pages_processed += 1
            i += 2

            # Progressive write: update the output file immediately so crashes don't
            # discard work and the user can see LaTeX appearing in real time.
            if output_file:
                remaining_original = ''.join(parts[i:])
                try:
                    with open(output_file, 'w', encoding='utf-8') as _f:
                        _f.write(''.join(reconstructed_parts) + remaining_original)
                except Exception as _write_err:
                    logger.warning("Progressive write failed: %s", _write_err)
        else:
            reconstructed_parts.append(part)
            i += 1

    logger.info(
        "Reconstruction complete: %d/%d pages had equations, %d API calls made",
        pages_with_equations, pages_processed, api_calls,
    )

    return ''.join(reconstructed_parts)
