# Conversion findings: why LaTeX was missing and other issues

This document summarizes the analysis of the first full-scale conversion (Cengage Algebra, 689 pages) and the changes made so that **future conversions** produce correct LaTeX and fewer mistakes.

---

## 1. Why there was almost no LaTeX in the output

### Root cause

**Equation reconstruction was only run on a small fraction of pages** because of an overly strict “equation detection” heuristic.

- The reconstructor sends a page to the LLM only when `_has_likely_equations(page_text)` returns `True`.
- That function was designed to detect **garbled** math (e.g. `41t`, `sin 0`, `...(4.6)`). After OCR **cleanup**, many pages no longer contained those exact patterns (e.g. `x*` was already fixed to `x²`, `¥` to `√`).
- So most pages were never sent to the LLM and kept as plain OCR text. Only **~160 of 689** pages were reconstructed; the rest had no `$...$` / `$$...$$` wrapping.

### Fixes applied

1. **Broader equation detection** (`equation_reconstructor._has_likely_equations`):
   - **Math-like content**: Any of Unicode math (², ³, √, ∫, ∑, π, θ, α, β, …), relations (≤, ≥, ≠, ×, ·, ∞), LaTeX (`\frac`, `\(`, `\[`, `$...$`, `$$`), or equation-like lines (`x = ...`, `f(x) = ...`) now triggers reconstruction.
   - **Medium (garbled) indicators**: Threshold lowered from “≥ 2 matches” to “≥ 1 match” so more pages qualify.
   - Result: Many more pages are now sent to the LLM, so LaTeX should appear wherever math exists.

2. **Stronger system prompt** (reconstructor):
   - Explicit instruction: **every** equation must be wrapped in `$...$` or `$$...$$`; do **not** leave math as plain Unicode (², √, π) or plain text.

3. **Option to reconstruct every page** (`--reconstruct-all-pages` and config `reconstruct_all_pages`):
   - For heavily mathematical books, you can force reconstruction on **all** pages (no heuristic). Slower but guarantees every page is processed.

---

## 2. Other types of mistakes observed

| Issue | Cause | Mitigation |
|------|--------|------------|
| **Stray `$` in text** (e.g. `$0 $2`, `$C, $C`) | OCR or formatting produced literal `$` (e.g. subscripts like C₀, C₁). Pages that were **not** reconstructed kept these. | Sending more pages to reconstruction (broader detection + optional `--reconstruct-all-pages`) reduces this; the LLM normalizes to proper `$...$` when run. |
| **`V` instead of `√`** (e.g. `Vx`, `V(x+1)`) | OCR often reads the radical symbol as “V”. | Added OCR cleanup substitutions: `V(` and `Vx` in equation context (after `=`, `+`, `-`, space) → `√(` and `√x`. |
| **OCR gibberish** (e.g. `B2culyeeees`, `Coonan wiidinwn`) | Tesseract misreads characters or merges words. | No automatic fix yet. Option for later: spell-check or “garbled line” detection; for now documented. |
| **Broken layout** (equations split across lines oddly) | OCR line breaks and cleaning/formatting. | Reconstruction and prompt ask the model to preserve multi-line structure; broader reconstruction helps. |
| **Digit/letter confusion** (e.g. `1.5]` vs `1.56`) | OCR misreads 6 as ], etc. | Not handled automatically; could add targeted substitutions if patterns recur. |

---

## 3. Recommendations for next runs

- Use **`--reconstruct`** so equation reconstruction runs (with the new, broader detection).
- For **math-heavy** books where you want LaTeX on every page, use **`--reconstruct-all-pages`** (or set `reconstruct_all_pages: true` in config). Expect more API calls and time.
- Ensure **OCR cleanup** is enabled (default in `config.default.yaml` under `ocr.cleanup`) so watermarks, number blocks, and common math substitutions (including the new V→√) are applied before reconstruction.
- If a run is interrupted, **resume** is supported: re-run the same command; cached OCR and reconstruction results are reused.

---

## 4. Coordinate Geometry vs Calculus: why one had less LaTeX

After the Calculus book produced good LaTeX and the Coordinate Geometry book produced very little:

- **Reconstruction ran on almost all pages in both**: Coord Geom had **498/510 pages** sent to the LLM (log: “498 API calls made”). So the “equation detection” heuristic was not the bottleneck for Coord Geom.
- **Difference is LLM output behavior**: For Calculus, the model consistently returned `$...$` and `$$...$$` and `\frac{}{}`. For Coordinate Geometry, the same pipeline and prompt produced mostly **Unicode math** (², √, ′) and **plain text** with almost no LaTeX delimiters. The few `$` in the Coord Geom file are stray characters (e.g. “tan $=”, “4sin $e0s$”), not proper math delimiters.
- **Likely causes**: (1) Coord Geom OCR/cleanup left many equations “clean” (x², y², √) so the model may have left them as-is instead of wrapping in LaTeX; (2) model non-determinism/temperature; (3) different mix of content (e.g. more MCQs, “Fig.” references) so the model focused on structure rather than equation formatting.
- **Implication**: Pipeline fixes (broader detection, prompt) are necessary but not sufficient; **output quality can vary by book**. Options: stricter prompt, post-process to wrap obvious math in `$...$`, or use `--reconstruct-all-pages` and a follow-up “LaTeX wrap” pass.

---

## 5. RAG suitability of current output

| Aspect | Current state (e.g. Coord Geom) | Good for RAG? |
|--------|---------------------------------|---------------|
| **Retrieval** | Chunks contain concepts, problem statements, equations as Unicode/plain text. Embeddings will capture “circle”, “parabola”, “x² + y²”, etc. | **Partially** – retrieval can still find relevant sections. |
| **Display / rendering** | Equations are not in `$...$` or `$$...$$`, so they won’t render as math in UIs (e.g. KaTeX, MathJax). | **No** – not suitable if the agent or UI must show rendered equations. |
| **Correctness** | OCR and layout introduce errors: “IET-JEE”, “by'”, “x’ + y’ = #”, broken lines, stray symbols. | **Risky** – fine for high-level topic/concept search; risky if the agent must quote or derive exact formulae. |
| **Verdict** | Usable for **basic RAG** (topic retrieval, “what does this section cover?”). **Not ideal** for a tutoring agent that needs to show correct, renderable math and precise steps. | For production tutoring/RAG, **building a better pipeline or adding a LaTeX normalization / wrap step** is recommended. |

---

## 6. Files changed (summary)

- **`pdf2md/equation_reconstructor.py`**: Broader `_has_likely_equations`, `force` in `reconstruct_page`, `reconstruct_all_pages` in `reconstruct_equations`, stronger system prompt.
- **`pdf2md/cli.py`**: `--reconstruct-all-pages` flag and config `reconstruct_all_pages` passed into `reconstruct_equations`.
- **`pdf2md/ocr_cleanup.py`**: Substitutions for `V(` and `Vx` → `√(` and `√x` in equation context.
- **`docs/CONVERSION_FINDINGS.md`**: This document.
