# Mathematical Conversion: Failure Modes & Robustness Plan

This document lists where math can go wrong in PDF→Markdown conversion (OCR + rules) and how to make the system robust at scale.

---

## Part 1: Comprehensive List of Mathematical Failure Modes

### 1. Superscripts and subscripts

| Intended | OCR / raw text often gives | Domain |
|----------|----------------------------|--------|
| x², x³, xⁿ, a² + b² | x*, x?, x2, x3, xn, a2+b2 | Algebra, all |
| e^x, 10⁻⁵, 2ⁿ | ex, 10-5, 2n | Calculus, algebra |
| x₁, x₂, aₙ, f₀, μ₀, ε₀ | x1, x2, an, f0, μ0, e0 | All (indices, constants) |
| x₁², aₙ₊₁, Cₙᵣ | x12, an+1, Cnr | Combinatorics, sequences |
| Prime / derivative: f'(x) | f'(x) or f' (x) or f (x) | Calculus |

**Failure modes:** Flattened to ASCII; `*`/`?` for ²; digit vs subscript ambiguous; apostrophe for prime vs ².

---

### 2. Fractions and division

| Intended | OCR often gives | Domain |
|----------|------------------|--------|
| ½, ¼, ¾, ⅓, ⅔ | 1/2, 1 2, 12 | All |
| a/b, \frac{a}{b} | a b, a\b, a/b split across lines | All |
| (a+b)/(c+d) | (a+b)/(c+d) or (a+b) (c+d) | Algebra |
| \frac{dy}{dx} | dy/dx or dy dx | Calculus |

**Failure modes:** Fraction bar lost; numerator/denominator merged or split wrongly; Unicode fractions → ASCII.

---

### 3. Greek letters

| Letter | OCR / keyboard confusions | Used in |
|--------|---------------------------|---------|
| α (alpha) | a, @, o | Angles, coefficients |
| β (beta) | B, #, 8, 6 | Angles, coefficients, “Eliminating β” |
| γ (gamma) | y, 7 | Physics, eigenvalues |
| δ (delta) | d, 6, ∂ | Increments, Dirac |
| ε (epsilon) | e, e, 2 | Small numbers, permittivity ε₀ |
| θ (theta) | 0, 6, 8 | Angles (trig, polar) |
| λ (lambda) | A, 2 | Eigenvalues, wavelength |
| μ (mu) | u, µ, n | Coefficients, μ₀ |
| π (pi) | 41t, 4,r, n, pi | 3.14…, angles |
| ρ (rho) | p, q | Density, radius |
| σ (sigma) | o, 0 | Summation, std dev |
| τ (tau) | t, r | Time constant |
| φ, Φ (phi) | p, @, o | Angles, sets |
| ω (omega) | w, v | Angular frequency |
| Σ (Sigma) | E, sum | Summation |
| Π (Pi) | II, product | Product |
| Ω (Omega) | O, ohm | Sets, resistance |
| Δ (Delta) | A, D | Difference, Laplacian |

**Failure modes:** Greek → ASCII letter or digit; multi-character (e.g. 41t for π); case lost.

---

### 4. Trigonometry

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| sin θ, cos θ, tan θ | sin 0, cos 0, tan 0 | θ → 0 |
| sin²θ, cos²θ | sin2θ, sin'θ, sin 2 θ | Power vs argument |
| sin⁻¹(x), tan⁻¹(x) | sin-1(x), arcsin(x) | Inverse |
| sinh, cosh, tanh | sin h, cos h | Hyperbolic |
| cosec, csc | cosec, esc | Abbreviation |
| ° (degree) | 0, o, " | 45° → 450 |

**Failure modes:** Argument (θ) → 0; powers flattened; inverse notation; degree symbol lost.

---

### 5. Calculus

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| f'(x), f''(x) | f'(x), f (x), f''(x) | Prime placement |
| dy/dx, df/dx | dy dx, df dx | Fraction bar lost |
| ∂f/∂x, ∂²f/∂x² | df/dx, d2f/dx2 | Partial vs d |
| ∫ f(x)dx | J f(x)dx, integral f(x)dx | ∫ → J or “integral” |
| ∫₀^∞, ∫_a^b | int 0 to inf, [a,b] integral | Limits |
| lim_{x→0} | lim x->0, lim as x tends to 0 | Limit notation |
| ∑_{i=1}^n aᵢ | sum i=1 to n ai, E ai | Summation |
| ∏_{k=1}^n | product, II | Product |
| ẋ, ẍ | x., x.. | Time derivative |

**Failure modes:** Integral/sum/product symbols wrong; limits flattened; partial ∂ vs d; primes lost.

---

### 6. Algebra: operators and relations

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| × (multiply) | x, @, *, . | Between numbers/vars |
| · (dot product) | . , * | Scalar product |
| ±, ∓ | +-, -+ | Sign |
| ≠ | !=, #, =/= | Not equal |
| ≈ | ~, ~~ | Approximate |
| ≡ | =, == | Congruent/equiv |
| ∝ | oc, alpha | Proportional |
| ≤, ≥ | <=, >=, <, > | Inequalities |
| ≪, ≫ | <<, >> | Much less/greater |
| ∈, ∉ | e, in | Element of |
| ⊂, ⊃, ∪, ∩ | c, U, n | Set notation |
| ∅ | {}, 0 | Empty set |
| ℕ, ℤ, ℚ, ℝ, ℂ | N, Z, Q, R, C | Number sets |

**Failure modes:** Symbol → ASCII; multi-char (e.g. <= for ≤); blackboard bold lost.

---

### 7. Coordinate geometry and vectors

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| **v**, v⃗ | v, vec v | Vector arrow/emphasis |
| î, ĵ, k̂ | i, j, k | Unit vectors |
| |v|, ‖v‖ | |v|, ||v|| | Magnitude |
| (a·b), (a×b) | (a.b), (a x b) | Dot, cross |
| P(x₁,y₁) | P(x1,y1), P(x,y) | Point coords |
| \vec{AB} | AB, A B | Vector from A to B |

**Failure modes:** Arrows and hats lost; magnitude bars → | or 1; dot/cross → . / x.

---

### 8. Matrices and determinants

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| [a b; c d] | a b c d, or one per line | Matrix layout |
| |A| (determinant) | |A|, det(A) | Confusion with abs |
| aᵢⱼ | aij, a i j | Subscripts |
| Aᵀ, A⁻¹ | AT, A-1 | Transpose, inverse |

**Failure modes:** 2D layout → flat or wrong line breaks; determinant vs absolute value.

---

### 9. Special symbols (misc)

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| ∞ | 00, oo, inf | Infinity |
| ∠, ∡ | angle, < | Angle |
| ⊥, ∥ | perp, parallel | Perp, parallel |
| ° | 0, o | Degree |
| ′ (prime) | ', ' | Minute, derivative |
| …, ⋯ | ..., .. | Ellipsis |
| √ | v, ¥, sqrt, V | Square root |
| ∛, ⁿ√ | cube root, n-th root | Higher roots |

**Failure modes:** Symbol → letters/digits; prime vs apostrophe; root symbol and extent wrong.

---

### 10. Standard terms and abbreviations

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| w.r.t. | wrt, w.r.t, with respect to | Spacing/dots |
| iff | if and only if | Abbreviation |
| L.H.S., R.H.S. | LHS, RHS, L.H.S | Left/right hand side |
| i.e., e.g. | ie, eg | Spacing |
| s.t. | such that | Abbreviation |
| ∀, ∃ | for all, there exists | Quantifiers |
| “Sol.” | Sol, Solution | Solution block |
| “Example 1.2” | Example 1.2, Ex 1.2 | Labeling |

**Failure modes:** Dots/spaces lost; subscripts on L/R; symbols → words.

---

### 11. Number formatting

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| 3.14 | 3,14 or 3 14 | Decimal separator |
| 6.02×10²³ | 6.02 10^23, 6.02e23 | Scientific notation |
| 10⁻⁵ | 10-5, 10^-5 | Negative exponent |
| 1,000 | 1 000 or 1000 | Thousands |

**Failure modes:** Exponent flattened; × lost; comma/space/period confusion.

---

### 12. Parentheses and grouping

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| ( ), [ ], { } | ( ), [ ], { } or mixed | Nesting |
| |x| | |x|, 1x1 | Absolute value |
| (a+b)/c | (a+b)/c or (a+b) c | Grouping |

**Failure modes:** ( ) confused with 1 l I; brackets changed; absolute value bars → 1 or |.

---

### 13. Complex numbers

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| i = √(-1) | i = sqrt(-1), i = V-1 | Imaginary unit |
| z = x + iy | z = x + i y | Spacing |
| z̄ (conjugate) | z bar, z*, z' | Conjugate |
| Re(z), Im(z) | Re(z), Im(z) | Real/imaginary part |
| |z| | |z| | Modulus |

**Failure modes:** Conjugate bar lost; i → 1 or l; Re/Im spacing.

---

### 14. Probability and statistics

| Intended | OCR often gives | Notes |
|----------|------------------|--------|
| P(A), E[X], Var(X) | P(A), E[X], Var(X) | Notation |
| σ², μ | sigma^2, mu | Mean, variance |
| ⁿCᵣ, C(n,r) | nCr, C(n,r) | Combinations |
| (n choose r) | (n choose r) | Verbal |

**Failure modes:** Subscripts/superscripts on n,r; σ,μ → sigma/mu or wrong char.

---

### 15. Equation layout and structure

| Issue | Manifestation |
|-------|----------------|
| Inline vs display | Equation in middle of sentence vs centred block |
| Equation numbers | (1.1), (4.6) on same line vs orphan line |
| Multi-line equations | Alignment (e.g. = at continuation) broken |
| Line breaks | Equation split across lines wrongly |
| “Therefore”, “Hence” | Run into equation or next paragraph |

**Failure modes:** Layout lost; number detached; alignment lost; logical flow broken.

---

### 16. Domain-specific gotchas (short)

- **Algebra:** Powers (x², xⁿ), roots (√, ⁿ√), ±, ∓, long polynomials, subscripts on coefficients.
- **Trigonometry:** sin/cos/tan + θ; sin²θ; inverse (sin⁻¹); degree °; period 2π.
- **Calculus:** f', dy/dx, ∂; ∫, ∑, ∏; limits; integrals with bounds.
- **Coordinate geometry:** Points (x₁,y₁); distance; slope; intercepts; √(x²+y²).
- **Vectors:** **a**, a⃗; î, ĵ, k̂; ·, ×; |a|; components a₁,a₂,a₃.
- **Linear algebra:** Matrices, determinants, transpose, inverse, eigenvalues λ.

---

## Part 2: Making the System Robust at Scale

### High-level strategy: hybrid pipeline

1. **OCR + light rule-based cleanup** (current): watermarks, obvious substitutions, sidebar blocks.
2. **Optional equation-region detection**: identify paragraphs/lines that are mostly math.
3. **LLM-based math normalization**: send only those regions (or full page) to an LLM with a **math-specific prompt** and **structured output** (e.g. LaTeX in `$...$` / `$$...$$`).
4. **Validation and fallback**: validate LaTeX (balance, known commands); fallback to original or flag.

Rule-only cleanup cannot cover all of Part 1. Robustness at scale needs an LLM step (existing `--reconstruct` or a dedicated math step) plus validation and clear prompts.

---

### 2.1 Strengthen the LLM (reconstructor) for math

- **Expand system prompt** with:
  - Full list of domains: algebra, trigonometry, calculus, coordinate geometry, vectors, matrices, probability, etc.
  - Explicit symbol list: Greek (α,β,...,ω, Α,...,Ω), operators (×, ·, ±, ≤, ≥, ∈, ∑, ∫, ∂, √, ∞, etc.), and their LaTeX equivalents.
  - Rules: “Always use $...$ and $$...$$; preserve equation numbers; do not rephrase prose; fix only math and obvious OCR errors.”
- **Output format**: Require Markdown with LaTeX math only where equations are (no free-form “fixes” outside math blocks).
- **Per-page or per-region**: Keep page-by-page (or region-by-region) so context is clear and tokens are bounded.

This makes the existing `--reconstruct` step the main lever for correctness across all the failure modes above.

---

### 2.2 Optional: equation-region detection

- Use **existing** `equation_detector` (or a simple heuristic: lines with high density of =, +, -, /, digits, single letters) to get “equation regions.”
- Send only those snippets + one line of context to the LLM: “Convert this line to a single LaTeX equation: …”
- Pros: fewer tokens, focused task. Cons: context loss for multi-line or “hence”-style flow.

Use this if cost/latency is critical; otherwise full-page reconstruction is simpler and more robust.

---

### 2.3 Validation layer (post-LLM)

- **Delimiter balance**: Count `$`, `(`, `)`, `[`, `]`, `{`, `}` in math blocks; flag if unbalanced.
- **Allowlist (optional)**: Known LaTeX commands and Unicode math symbols; flag unknown tokens.
- **Fallback**: If validation fails, keep original OCR text (or rule-cleaned only) and log for review.

This catches gross errors and prevents broken LaTeX from breaking downstream renderers.

---

### 2.4 Config and maintainability

- **Central “math spec”**: One config or module that lists:
  - All symbols (Unicode + LaTeX) by domain (algebra, trig, calculus, …).
  - Optional: mapping from common OCR mistakes → correct form (for rules or for prompt examples).
- **Extend `ocr_cleanup`** only for **unambiguous**, high-impact rules (e.g. θ→0 in “sin 0” → “sin θ” only when clearly trig). Leave the rest to the LLM to avoid over-correction.

This keeps rules minimal and keeps “source of truth” for math in one place.

---

### 2.5 Recommended pipeline (end-to-end)

```
PDF input
  → [PyMuPDF or OCR with Tesseract]
  → Raw text per page
  → OCR cleanup (watermarks, standalone-number blocks, safe substitutions: x*→x², ¥→√, etc.)
  → Format to Markdown (headings, page markers)
  → [Optional] Equation-region detection
  → LLM reconstruction (full page or per region):
       - System prompt: math domains + symbol list + “output only Markdown with LaTeX math”
       - User prompt: “Fix all math and OCR errors in this page; keep prose unchanged”
  → Validation (balance, allowlist)
  → Final Markdown (with $...$ and $$...$$)
  → [Optional] Human review queue for low-confidence or validation-failed pages
```

---

### 2.6 What to implement next (priority)

1. **Prompt and spec**: Extend `_SYSTEM_PROMPT` in `equation_reconstructor.py` with the domain list and symbol list from this doc (and optionally a short “common OCR → LaTeX” list).
2. **Validation**: Add a small `validate_math_latex(text)` that checks balance of `$`, `(`, `)`, `{`, `}` in math blocks and optionally allows only known `\command` and symbols.
3. **Config**: Add a `math_spec` or `reconstruct` section in config for “strict LaTeX only” / “allow Unicode” / “validation level”.
4. **Optional**: Use `equation_detector` to send only equation snippets to the LLM and merge back (for cost/latency).
5. **Optional**: Confidence or “needs review” flag per page when validation fails or when the model outputs very short/long vs input.

This gives you a single, maintainable place (this spec + reconstructor + validation) to cover all the mathematical failure modes listed above and scale reliably.

---

## Part 3: Implementation Roadmap

| Priority | Task | Purpose |
|----------|------|--------|
| P0 | Expand reconstructor system prompt with full math domains + symbol list | Single lever to fix all failure modes via LLM |
| P0 | Add LaTeX/math validation (delimiter balance, optional allowlist) | Catch broken output; fallback to original |
| P1 | Add config section for reconstruct (strict LaTeX, validation level) | Tune behavior without code change |
| P1 | Document “run with --reconstruct” for scanned OCR output | Ensure users get correct equations |
| P2 | Optional: equation-region detection → LLM only for those lines | Reduce cost/latency |
| P2 | Optional: per-page “needs review” when validation fails | Human-in-the-loop for edge cases |
| P3 | Extend ocr_cleanup with a few safe, high-impact rules (e.g. sin 0→sin θ in obvious trig context) | Reduce load on LLM; keep rules minimal |
