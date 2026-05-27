"""
chemistry_cleanup.py — OCR post-processing substitutions specific to chemistry content.

Handles common OCR errors in chemistry text:
- Chemical formula subscripts (H20 → H₂O, C6H12O6 → C₆H₁₂O₆)
- Ion charges (Fe3+ → Fe³⁺, SO42- → SO₄²⁻)
- Reaction arrows and special chemistry symbols
- Thermodynamic notation
"""

from __future__ import annotations

import re
from typing import Sequence

# Subscript/superscript unicode maps
_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_SUP_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")

# Common chemical formulas with their corrected forms (OCR errors → proper Unicode)
CHEMISTRY_SUBSTITUTIONS: list[tuple[str, str]] = [
    # ── Reaction arrows ──────────────────────────────────────────────────────
    # OCR often reads ⇌ (equilibrium) as = or => or <=>
    (r"<=>\s*", "⇌ "),
    (r"<--?>", "⇌"),
    (r"(?<![<=-])=(?![>=])\s*>", "→"),          # lone = > that isn't part of >= or =>
    # ── Common OCR formula errors ─────────────────────────────────────────────
    # H20 (zero) → H₂O
    (r"\bH20\b", "H₂O"),
    (r"\bH2O\b", "H₂O"),
    (r"\bCO2\b", "CO₂"),
    (r"\bSO2\b", "SO₂"),
    (r"\bSO3\b", "SO₃"),
    (r"\bNO2\b", "NO₂"),
    (r"\bNH3\b", "NH₃"),
    (r"\bCH4\b", "CH₄"),
    (r"\bHCl\b", "HCl"),
    (r"\bH2SO4\b", "H₂SO₄"),
    (r"\bH3PO4\b", "H₃PO₄"),
    (r"\bHNO3\b", "HNO₃"),
    (r"\bNaOH\b", "NaOH"),
    (r"\bKOH\b", "KOH"),
    (r"\bNaCl\b", "NaCl"),
    (r"\bCaCO3\b", "CaCO₃"),
    (r"\bCa\(OH\)2\b", "Ca(OH)₂"),
    (r"\bFe2O3\b", "Fe₂O₃"),
    (r"\bFe3O4\b", "Fe₃O₄"),
    (r"\bAl2O3\b", "Al₂O₃"),
    (r"\bCuSO4\b", "CuSO₄"),
    (r"\bMgSO4\b", "MgSO₄"),
    (r"\bK2Cr2O7\b", "K₂Cr₂O₇"),
    (r"\bKMnO4\b", "KMnO₄"),
    (r"\bC6H6\b", "C₆H₆"),
    (r"\bC6H12O6\b", "C₆H₁₂O₆"),
    (r"\bCH3OH\b", "CH₃OH"),
    (r"\bC2H5OH\b", "C₂H₅OH"),
    (r"\bCH3COOH\b", "CH₃COOH"),
    # ── Ion charges: convert OCR-style "Fe3+" → "Fe³⁺" ─────────────────────
    # Pattern: element symbol(s) + digit + + or -
    (r"([A-Z][a-z]?)(\d)\+", lambda m: m.group(1) + m.group(2).translate(_SUP_DIGITS) + "⁺"),
    (r"([A-Z][a-z]?)(\d)-(?!\d)", lambda m: m.group(1) + m.group(2).translate(_SUP_DIGITS) + "⁻"),
    # Simple +/- ion charges without digit
    (r"([A-Z][a-z]?)\+(?!\d)", r"\1⁺"),
    (r"([A-Z][a-z]?)-(?![A-Za-z\d])", r"\1⁻"),
    # ── Thermodynamic symbols ─────────────────────────────────────────────────
    # Delta H, G, S — OCR sometimes drops the Greek
    (r"\bDelta\s*H\b", "ΔH"),
    (r"\bDelta\s*G\b", "ΔG"),
    (r"\bDelta\s*S\b", "ΔS"),
    (r"\bdeltaH\b", "ΔH"),
    (r"\bdeltaG\b", "ΔG"),
    (r"\bdeltaS\b", "ΔS"),
    # E° (standard electrode potential) — OCR reads ° as 0 or o
    (r"\bE0\b(?=\s*[=\(\[])", "E°"),
    (r"\bE\^0\b", "E°"),
    # ── Concentration / equilibrium constants ─────────────────────────────────
    (r"\bKp\b", "Kₚ"),
    (r"\bKc\b", "K_c"),
    (r"\bKa\b", "Kₐ"),
    (r"\bKb\b", "K_b"),
    (r"\bKsp\b", "K_sp"),
    (r"\bKw\b", "K_w"),
    # ── State symbols — ensure spacing ────────────────────────────────────────
    (r"\(aq\)", "(aq)"),
    (r"\(s\)", "(s)"),
    (r"\(l\)", "(l)"),
    (r"\(g\)", "(g)"),
    # ── Oxidation state: Roman numerals in parentheses e.g. Fe(III) ──────────
    # Leave as-is; LLM handles LaTeX wrapping
]


def apply_chemistry_substitutions(text: str) -> str:
    """Apply chemistry-specific OCR substitutions to raw text."""
    result = text
    for pattern, replacement in CHEMISTRY_SUBSTITUTIONS:
        if callable(replacement):
            result = re.sub(pattern, replacement, result)
        else:
            result = re.sub(pattern, replacement, result)
    return result
