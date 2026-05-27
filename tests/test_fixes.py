"""Unit tests for the pipeline bug fixes."""
import sys
sys.path.insert(0, r"c:\Personal\EdAI\Internal Agents\Markdown conversion\Tech")

from pdf2md.question_extractor import _fix_latex_escapes, _fix_extracted_strings, _parse_json_response


def test_tab_escape_fix():
    """\\text{ should not become tab+ext{ after json.loads()"""
    # Simulate LLM output with unescaped \text (single backslash in JSON string)
    raw = r'[{"question_number":1,"text":"$\text{Fe}(\text{H}_2\text{O})_6$","options":null,"answer":null,"marks":null}]'
    qs = _parse_json_response(raw)
    assert len(qs) == 1, f"Expected 1 question, got {len(qs)}"
    text = qs[0]["text"]
    assert "\text" in text or "\\text" in text, f"Expected \\text in output, got: {repr(text)}"
    assert "\t" not in text, f"Tab character found in text: {repr(text)}"
    print(f"PASS test_tab_escape_fix: text = {text[:50]}")


def test_frac_escape_fix():
    """\\frac{ should not become formfeed+rac{ after json.loads()"""
    raw = r'[{"question_number":1,"text":"$\frac{1}{2}$","options":{"A":"$\frac{3}{4}$","B":"1"},"answer":"A","marks":"+3"}]'
    qs = _parse_json_response(raw)
    assert len(qs) == 1
    text = qs[0]["text"]
    assert "\x0c" not in text, f"Form feed character in text: {repr(text)}"
    assert "frac" in text, f"frac not found: {repr(text)}"
    print(f"PASS test_frac_escape_fix: text = {text}")


def test_beta_escape_fix():
    """\\beta should not become backspace+eta after json.loads()"""
    raw = r'[{"question_number":1,"text":"The value of $\beta$ and $\begin{pmatrix}1\\\\0\end{pmatrix}$","options":null,"answer":null,"marks":null}]'
    qs = _parse_json_response(raw)
    assert len(qs) == 1
    text = qs[0]["text"]
    assert "\x08" not in text, f"Backspace character in text: {repr(text)}"
    print(f"PASS test_beta_escape_fix: text = {text[:60]}")


def test_sqrt_fix():
    """¥ should be converted to \\sqrt"""
    result = _fix_extracted_strings({"text": r"the distance is $\frac{1}{¥6}$"})
    assert "¥" not in result["text"], f"¥ still in text: {result['text']}"
    assert "sqrt" in result["text"], f"sqrt not in text: {result['text']}"
    print(f"PASS test_sqrt_fix: text = {result['text']}")


def test_no_double_escape_regression():
    """Properly escaped \\\\text (double backslash in JSON) should remain correct."""
    raw = r'[{"question_number":1,"text":"$\\text{Fe}$","options":null,"answer":null,"marks":null}]'
    qs = _parse_json_response(raw)
    assert len(qs) == 1
    text = qs[0]["text"]
    assert "\\text" in text, f"Expected \\text in output, got: {repr(text)}"
    assert "\t" not in text, f"Tab found: {repr(text)}"
    print(f"PASS test_no_double_escape_regression: text = {text}")


def test_ocr_sqrt_substitution():
    """OCR cleanup should convert ¥6 → \\sqrt{6} in raw text."""
    from pdf2md.ocr_cleanup import clean_ocr_text
    raw = "the answer is ¥6 and also ¥{n+1} or ¥x"
    cleaned = clean_ocr_text(raw)
    assert "¥" not in cleaned, f"¥ not cleaned: {cleaned}"
    assert "sqrt" in cleaned, f"sqrt not in cleaned: {cleaned}"
    print(f"PASS test_ocr_sqrt_substitution: {cleaned}")


if __name__ == "__main__":
    test_tab_escape_fix()
    test_frac_escape_fix()
    test_beta_escape_fix()
    test_sqrt_fix()
    test_no_double_escape_regression()
    test_ocr_sqrt_substitution()
    print("\nAll tests passed!")
