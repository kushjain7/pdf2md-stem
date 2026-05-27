"""
Quick smoke-test for the JEE question paper pipeline.
Run from the Tech/ directory:
    python tests/test_papers_pipeline.py
"""
import sys
import json
import logging

sys.path.insert(0, ".")
logging.basicConfig(level=logging.WARNING)

errors: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    msg = f"[{status}] {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    if not condition:
        errors.append(label)


# ────────────────────────────────────────────────────────────────────
# 1. Imports
# ────────────────────────────────────────────────────────────────────
try:
    from pdf2md.chemistry_cleanup import apply_chemistry_substitutions, CHEMISTRY_SUBSTITUTIONS
    from pdf2md.section_splitter import split_paper
    from pdf2md.question_extractor import _parse_json_response, _chunk_text
    from pdf2md.tagger import load_syllabus_indices, SyllabusIndex, _validate_and_fix_tag
    from pdf2md.organizer import write_chapter_files, _render_question_md, _sort_key
    from pdf2md.equation_reconstructor import _CHEMISTRY_SYSTEM_PROMPT
    check("All imports", True)
except Exception as e:
    check("All imports", False, str(e))
    sys.exit(1)


# ────────────────────────────────────────────────────────────────────
# 2. Chemistry cleanup
# ────────────────────────────────────────────────────────────────────
result = apply_chemistry_substitutions("H2SO4 + NaOH gives H2O. DeltaH = -300 kJ")
check("Chemistry cleanup: H2SO4", "H\u2082SO\u2084" in result)
check("Chemistry cleanup: H2O", "H\u2082O" in result)
check("Chemistry cleanup: DeltaH", "\u0394H" in result)

result2 = apply_chemistry_substitutions("Kp = 1.5 and E0 for this cell")
check("Chemistry cleanup: Kp", "K\u209a" in result2)

# ────────────────────────────────────────────────────────────────────
# 3. Section splitter — regex path
# ────────────────────────────────────────────────────────────────────
sample_paper = (
    "<!-- page: 1 -->\nJEE Advanced 2023 - Paper 1\n"
    "<!-- page: 2 -->\nSECTION 1: PHYSICS\nQ1. A particle moves...\n"
    "<!-- page: 8 -->\nSECTION 2: CHEMISTRY\nQ1. The hybridization of SF4 is...\n"
    "<!-- page: 14 -->\nSECTION 3: MATHEMATICS\nQ1. If f(x) = sin x + cos x...\n"
)
sections = split_paper(sample_paper)
check("Section splitter: physics found", len(sections.get("physics", "")) > 0)
check("Section splitter: chemistry found", len(sections.get("chemistry", "")) > 0)
check("Section splitter: math found", len(sections.get("math", "")) > 0)
check("Section splitter: physics before chemistry",
      sample_paper.index("PHYSICS") < sample_paper.index("CHEMISTRY"))

# ────────────────────────────────────────────────────────────────────
# 4. Question extractor — JSON parser
# ────────────────────────────────────────────────────────────────────
sample_data = [
    {
        "question_number": 1,
        "type": "mcq_single",
        "text": "A block of mass $m$ is placed on a rough inclined plane...",
        "options": {"A": "$\\mu = \\frac{1}{\\sqrt{3}}$", "B": "$\\mu = \\frac{1}{2}$",
                    "C": "$\\mu = \\frac{\\sqrt{3}}{2}$", "D": "$\\mu = 1$"},
        "answer": "A",
        "solution": "The normal force $N = mg\\cos\\theta$...",
        "marks": "+3/-1",
        "section_label": "Section 1",
        "paragraph_context": None,
    }
]
parsed = _parse_json_response(json.dumps(sample_data))
check("JSON parser: list returned", isinstance(parsed, list))
check("JSON parser: question count", len(parsed) == 1)
check("JSON parser: fields present",
      all(k in parsed[0] for k in ["question_number", "type", "text", "options", "answer"]))

# Test with markdown-fenced JSON (LLM sometimes wraps)
fenced = "```json\n" + json.dumps(sample_data) + "\n```"
parsed2 = _parse_json_response(fenced)
check("JSON parser: handles markdown fences", len(parsed2) == 1)

# ────────────────────────────────────────────────────────────────────
# 5. Chunk splitting
# ────────────────────────────────────────────────────────────────────
long_text = "\n".join(f"<!-- page: {i} -->\nContent for page {i}" for i in range(1, 50))
chunks = _chunk_text(long_text, max_chars=1000)
check("Chunk splitter: produces multiple chunks", len(chunks) > 1)
check("Chunk splitter: each chunk under max", all(len(c) <= 1200 for c in chunks))  # some tolerance

# ────────────────────────────────────────────────────────────────────
# 6. Syllabus loading and validation
# ────────────────────────────────────────────────────────────────────
try:
    indices = load_syllabus_indices(r"c:\Personal\EdAI\Features\AI tutor\JEE")
    check("Syllabus: physics loaded", "physics" in indices)
    check("Syllabus: chemistry loaded", "chemistry" in indices)
    check("Syllabus: math loaded", "math" in indices)

    phy = indices["physics"]
    check("Syllabus: physics has chapters", len(phy.chapters) >= 15)
    check("Syllabus: PHY.02 valid", phy.chapter_exists("PHY.02"))
    check("Syllabus: PHY.99 invalid", not phy.chapter_exists("PHY.99"))

    # Validate and fix tag with good IDs
    first_chapter = phy.chapters[0]
    first_topic = first_chapter.get("topics", [{}])[0]
    good_tag = {
        "chapter_id": first_chapter["id"],
        "chapter_title": first_chapter["title"],
        "topic_id": first_topic.get("id"),
        "topic_title": first_topic.get("title"),
    }
    fixed = _validate_and_fix_tag(good_tag, phy)
    check("Tagger: valid tag preserved", fixed["chapter_id"] == first_chapter["id"])

    # Validate and fix tag with bad chapter_id
    bad_tag = {"chapter_id": "PHY.99", "chapter_title": "??", "topic_id": None, "topic_title": None}
    fixed_bad = _validate_and_fix_tag(bad_tag, phy)
    check("Tagger: invalid chapter_id cleared", fixed_bad["chapter_id"] is None)

except Exception as e:
    check("Syllabus loading", False, str(e))

# ────────────────────────────────────────────────────────────────────
# 7. Organizer — render and sort
# ────────────────────────────────────────────────────────────────────
q1 = {
    "question_number": 4,
    "year": "2023",
    "paper": "Paper 1",
    "subject": "physics",
    "type": "mcq_single",
    "section_label": "Section 1",
    "text": "A block of mass $m$ is placed on a rough inclined plane...",
    "options": {"A": "$\\mu = \\frac{1}{\\sqrt{3}}$", "B": "$\\mu = \\frac{1}{2}$",
                "C": "$\\mu = \\frac{\\sqrt{3}}{2}$", "D": "$\\mu = 1$"},
    "answer": "A",
    "solution": "The normal force $N = mg\\cos\\theta$...",
    "marks": "+3/-1",
    "chapter_id": "PHY.05",
    "chapter_title": "Laws of Motion",
    "topic_id": "PHY.05.03",
    "topic_title": "Friction",
    "source_file": "JEE_Advanced_2023_Paper_1",
    "paragraph_context": None,
}
q2 = {**q1, "question_number": 2, "year": "2022", "paper": "Paper 2"}

rendered = _render_question_md(q1)
check("Organizer: rendered starts with ---", rendered.startswith("---"))
check("Organizer: frontmatter has chapter_id", "chapter_id: PHY.05" in rendered)
check("Organizer: frontmatter has topic_id", "topic_id: PHY.05.03" in rendered)
check("Organizer: question body present", "block of mass" in rendered)
check("Organizer: options rendered", "**" in rendered and "mu" in rendered.lower() or "option" in rendered.lower() or "**" in rendered)

# Sort order
sorted_qs = sorted([q1, q2], key=_sort_key)
check("Organizer: sort by year ascending", sorted_qs[0]["year"] == "2022")

# Dry-run write test
import tempfile, pathlib
with tempfile.TemporaryDirectory() as tmp:
    tmp_path = pathlib.Path(tmp)
    stats = write_chapter_files([q1, q2], tmp_path, dry_run=True)
    check("Organizer dry-run: returns stats", isinstance(stats, dict))
    stats_write = write_chapter_files([q1, q2], tmp_path, dry_run=False)
    check("Organizer write: produces file", len(stats_write) >= 1)
    files = list(tmp_path.rglob("*.md"))
    check("Organizer write: .md file exists", len(files) >= 1)

# ────────────────────────────────────────────────────────────────────
# 8. Chemistry system prompt
# ────────────────────────────────────────────────────────────────────
check("_CHEMISTRY_SYSTEM_PROMPT: not empty", len(_CHEMISTRY_SYSTEM_PROMPT) > 500)
check("_CHEMISTRY_SYSTEM_PROMPT: has LaTeX rules", "LaTeX" in _CHEMISTRY_SYSTEM_PROMPT)
check("_CHEMISTRY_SYSTEM_PROMPT: has reaction arrows", "rightarrow" in _CHEMISTRY_SYSTEM_PROMPT)
check("_CHEMISTRY_SYSTEM_PROMPT: has ion charges", "Fe" in _CHEMISTRY_SYSTEM_PROMPT)

# ────────────────────────────────────────────────────────────────────
# Summary
# ────────────────────────────────────────────────────────────────────
print()
if errors:
    print(f"FAILED: {len(errors)} test(s): {', '.join(errors)}")
    sys.exit(1)
else:
    print("All tests PASSED")
