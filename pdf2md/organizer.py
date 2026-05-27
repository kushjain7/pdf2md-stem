"""
organizer.py — Group tagged questions by chapter and write per-chapter Markdown files.

Output structure:
    output_dir/
      Physics/
        PHY.01 - Units and Measurements.md
        PHY.02 - Kinematics.md
        ...
      Chemistry/
        CHM.01 - Some Basic Concepts in Chemistry.md
        ...
      Math/
        MATH.01 - Basic Mathematics.md
        ...
      _untagged/
        untagged_questions.md
      _raw/
        (raw converted markdown files, placed here by the CLI)

Each chapter file contains all questions for that chapter, sorted by year -> paper -> question_number.
Each question is rendered with a YAML frontmatter block and Markdown body.

Question ID format (image-backtrack ready):
    JEE_ADV_{year}_P{paper_num}_{subject_code}_{section_num}_Q{question_num:02d}
    Example: JEE_ADV_2024_P1_PHY_S3_Q09

Image backtracking fields in frontmatter:
    source_pdf:   original PDF filename (e.g. JEE_Adv_2024_1.pdf)
    source_pages: [12, 13]  — page numbers in the original PDF
    has_figure:   true/false — question references a diagram/figure
    figure_ref:   JEE_ADV_2024_P1_PHY_S3_Q09_fig  — deterministic image filename
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

logger = logging.getLogger("pdf2md.organizer")

# Map subject names to output folder names
_SUBJECT_FOLDERS = {
    "physics": "Physics",
    "chemistry": "Chemistry",
    "math": "Math",
}

# Short codes for subject, used in question IDs
_SUBJECT_CODES = {
    "physics": "PHY",
    "chemistry": "CHM",
    "math": "MATH",
}

_QUESTION_TYPE_LABELS = {
    "mcq_single": "MCQ (Single Correct)",
    "mcq_multiple": "MCQ (Multiple Correct)",
    "integer": "Integer Answer",
    "numerical": "Numerical Answer",
    "matrix_match": "Matrix Match",
    "paragraph": "Paragraph Based",
}


def _sanitize_filename(name: str) -> str:
    """Remove characters that are invalid in filenames."""
    return re.sub(r'[<>:"/\\|?*]', "", name).strip()


def _build_question_id(q: dict[str, Any]) -> str:
    """
    Build a stable, image-backtrack-ready question ID.

    Format: JEE_ADV_{year}_P{paper_num}_{subject_code}_{section_tag}_Q{num:02d}
    Example: JEE_ADV_2024_P1_PHY_S3_Q09
    """
    year = str(q.get("year") or "").replace(" ", "") or "XXXX"

    # Extract paper number
    paper_raw = str(q.get("paper") or "")
    paper_num_match = re.search(r"(\d+)", paper_raw)
    paper_num = paper_num_match.group(1) if paper_num_match else "X"

    # Subject code
    subject = (q.get("subject") or "").lower()
    subj_code = _SUBJECT_CODES.get(subject, subject.upper()[:4])

    # Section tag (e.g. "SECTION 3" -> "S3", "Part A" -> "PA")
    section_raw = str(q.get("section_label") or "")
    sec_tag = ""
    sec_num_match = re.search(r"(\d+)", section_raw)
    if sec_num_match:
        sec_tag = f"S{sec_num_match.group(1)}"
    elif section_raw:
        # Take initials
        sec_tag = "".join(w[0].upper() for w in section_raw.split() if w)[:3]

    # Question number
    q_num = q.get("question_number")
    if isinstance(q_num, int):
        q_num_str = f"Q{q_num:02d}"
    elif q_num:
        q_num_str = f"Q{q_num}"
    else:
        q_num_str = "QXX"

    parts = [f"JEE_ADV_{year}", f"P{paper_num}", subj_code]
    if sec_tag:
        parts.append(sec_tag)
    parts.append(q_num_str)
    return "_".join(parts)


def _render_options_block(q_type: str, opts: Any, answer: Any) -> str:
    """Render the options block depending on question type."""
    if not opts:
        return ""

    if q_type == "matrix_match" and isinstance(opts, dict):
        lines = ["", "**Match the Column:**", ""]
        _list_keys = {"List-I", "List-II", "Column-I", "Column-II", "column-i", "column-ii"}
        _answer_keys = {"A", "B", "C", "D"}
        list1 = opts.get("List-I") or opts.get("Column-I") or opts.get("column-i") or ""
        list2 = opts.get("List-II") or opts.get("Column-II") or opts.get("column-ii") or ""

        # Detect stray List-II continuation items: keys that are single uppercase letters
        # outside A-D (i.e. P, Q, R, S, T) — the LLM sometimes puts only the first item
        # in the "List-II" string and emits the rest as top-level option keys.
        stray_list2_keys = sorted(
            k for k in opts
            if k not in _list_keys and k not in _answer_keys and len(k) == 1 and k.isupper()
        )
        if stray_list2_keys:
            # Re-assemble complete List-II from the partial string + stray items
            existing_items = list2.strip() if list2.strip() else ""
            extra_items = "\n".join(f"({k}) {opts[k]}" for k in stray_list2_keys)
            list2 = (existing_items + "\n" + extra_items).strip() if existing_items else extra_items

        if list1:
            lines.append("**List-I:**")
            lines.append("")
            lines.append(list1)
            lines.append("")
        if list2:
            lines.append("**List-II:**")
            lines.append("")
            lines.append(list2)
            lines.append("")
        # Render A/B/C/D matching choices if present as top-level keys
        choice_keys = [k for k in opts if k in _answer_keys]
        if choice_keys:
            lines.append("**Matching options:**")
            lines.append("")
            for key in sorted(choice_keys):
                marker = "+" if key == answer else ""
                lines.append(f"**({marker}{key})** {opts[key]}  ")
        return "\n".join(lines)

    if isinstance(opts, dict):
        lines = ["", "**Options:**", ""]
        answer_val = answer
        # Handle answer as list (mcq_multiple)
        if isinstance(answer_val, list):
            correct_keys = set(str(a) for a in answer_val)
        else:
            correct_keys = {str(answer_val)} if answer_val is not None else set()

        for key in ["A", "B", "C", "D", "E"]:
            if key in opts:
                marker = "+" if key in correct_keys else ""
                lines.append(f"**({marker}{key})** {opts[key]}  ")
        return "\n".join(lines)

    return ""


def _render_question_md(q: dict[str, Any]) -> str:
    """Render a single question as a Markdown block with YAML frontmatter."""
    year = q.get("year") or ""
    paper = q.get("paper") or ""
    q_num = q.get("question_number") or ""
    subject = q.get("subject") or ""
    q_type = q.get("type") or ""
    chapter_id = q.get("chapter_id") or ""
    chapter_title = q.get("chapter_title") or ""
    topic_id = q.get("topic_id") or ""
    topic_title = q.get("topic_title") or ""
    marks = q.get("marks") or ""
    source_file = q.get("source_file") or ""
    source_pdf = q.get("source_pdf") or (f"{source_file}.pdf" if source_file else "")
    section_label = q.get("section_label") or ""
    has_figure = q.get("has_figure", False)
    source_pages = q.get("source_pages") or []

    # Build stable ID
    q_id = _build_question_id(q)

    # figure_ref: deterministic image filename for future image pipeline
    figure_ref = f"{q_id}_fig" if has_figure else ""

    # Format source_pages as YAML list
    pages_yaml = str(source_pages) if source_pages else "[]"

    # YAML frontmatter
    fm_lines = [
        "---",
        f"id: {q_id}",
        f"year: {year}",
        f"paper: {paper}",
        f"section: {subject.capitalize()}",
    ]
    if section_label:
        fm_lines.append(f"section_label: {section_label}")
    fm_lines += [
        f"type: {q_type}",
        f"chapter_id: {chapter_id}",
        f"chapter: {chapter_title}",
        f"topic_id: {topic_id}",
        f"topic: {topic_title}",
        f"marks: {marks}",
        f"source_file: {source_file}",
        f"source_pdf: {source_pdf}",
        f"source_pages: {pages_yaml}",
        f"has_figure: {str(has_figure).lower()}",
    ]
    if figure_ref:
        fm_lines.append(f"figure_ref: {figure_ref}")
    fm_lines.append("---")
    frontmatter = "\n".join(fm_lines)

    # Question header
    paper_label = f"JEE Advanced {year}, {paper}" if year and paper else "JEE Advanced"
    type_label = _QUESTION_TYPE_LABELS.get(q_type, q_type)
    header = f"### Question {q_num} — {paper_label}  _{type_label}_"

    # Paragraph context
    para_block = ""
    if q.get("paragraph_context"):
        para_block = f"\n> **Paragraph:**\n>\n> {q['paragraph_context']}\n"

    # Figure note
    figure_note = ""
    if has_figure:
        if figure_ref:
            figure_note = f"\n> **[Figure]** `{figure_ref}.png` _(to be linked when image pipeline runs)_\n"
        else:
            figure_note = "\n> **[Figure]** _(diagram referenced — image not yet extracted)_\n"

    # Question text
    q_text = q.get("text") or "_Question text not available._"

    # Options block (handles mcq, matrix_match)
    options_block = _render_options_block(q_type, q.get("options"), q.get("answer"))

    # Answer block
    answer = q.get("answer")
    answer_block = ""
    if answer is not None and q_type not in ("matrix_match",):
        if isinstance(answer, list):
            ans_str = ", ".join(str(a) for a in answer)
        else:
            ans_str = str(answer)
        answer_block = f"\n**Answer:** {ans_str}"
    elif answer is not None and q_type == "matrix_match":
        answer_block = f"\n**Answer:** {answer}"

    # Solution block
    solution_block = ""
    if q.get("solution"):
        solution_block = f"\n**Solution:**\n\n{q['solution']}"

    # Assemble
    parts = [
        frontmatter,
        "",
        header,
        para_block,
        figure_note,
        "",
        q_text,
        options_block,
        answer_block,
        solution_block,
        "",
        "---",
        "",
    ]
    return "\n".join(p for p in parts if p is not None)


def _sort_key(q: dict[str, Any]) -> tuple:
    """Sort questions by year, paper, question_number."""
    year = q.get("year") or 9999
    paper = q.get("paper") or ""
    qnum = q.get("question_number") or 999
    try:
        year_int = int(str(year))
    except (ValueError, TypeError):
        year_int = 9999
    try:
        qnum_int = int(str(qnum))
    except (ValueError, TypeError):
        qnum_int = 999
    return (year_int, paper, qnum_int)


def write_chapter_files(
    questions: list[dict[str, Any]],
    output_dir: str | Path,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """
    Group questions by subject + chapter and write one .md file per chapter.

    Parameters
    ----------
    questions : list of tagged question dicts
    output_dir : root output directory
    dry_run : if True, log what would be written but don't create files

    Returns
    -------
    dict mapping chapter file paths to number of questions written
    """
    out = Path(output_dir)

    # Separate tagged from untagged
    tagged = [q for q in questions if q.get("chapter_id")]
    untagged = [q for q in questions if not q.get("chapter_id")]

    logger.info(
        "Organizing %d tagged questions, %d untagged",
        len(tagged), len(untagged),
    )

    # Group by (subject, chapter_id)
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for q in tagged:
        subject = q.get("subject", "physics")
        chapter_id = q["chapter_id"]
        groups[(subject, chapter_id)].append(q)

    stats: dict[str, int] = {}

    for (subject, chapter_id), chapter_questions in sorted(groups.items()):
        chapter_questions.sort(key=_sort_key)

        folder_name = _SUBJECT_FOLDERS.get(subject, subject.capitalize())
        chapter_title = chapter_questions[0].get("chapter_title") or chapter_id
        filename = _sanitize_filename(f"{chapter_id} - {chapter_title}.md")
        file_path = out / folder_name / filename

        logger.info(
            "%s/%s: %d questions -> %s",
            folder_name, chapter_id, len(chapter_questions), filename,
        )

        if dry_run:
            stats[str(file_path)] = len(chapter_questions)
            continue

        file_path.parent.mkdir(parents=True, exist_ok=True)

        q_count = len(chapter_questions)
        years = sorted({str(q.get("year")) for q in chapter_questions if q.get("year")})
        year_range = f"{years[0]}-{years[-1]}" if len(years) > 1 else (years[0] if years else "")
        fig_count = sum(1 for q in chapter_questions if q.get("has_figure"))

        header = (
            f"# {chapter_id} — {chapter_title}\n\n"
            f"**Subject:** {folder_name}  \n"
            f"**Total Questions:** {q_count}  \n"
            f"**Years Covered:** {year_range}  \n"
            f"**Questions with figures:** {fig_count}  \n\n"
            f"---\n\n"
        )

        if file_path.exists():
            # Append only new (non-duplicate) questions, then refresh the header
            added = update_chapter_file(file_path, chapter_questions)
            if added:
                _refresh_chapter_header(file_path)
            total_in_file = len(re.findall(r"^id:\s*JEE_ADV_", file_path.read_text(encoding="utf-8"), re.MULTILINE))
            stats[str(file_path)] = total_in_file
        else:
            blocks = [header] + [_render_question_md(q) for q in chapter_questions]
            content = "\n".join(blocks)
            file_path.write_text(content, encoding="utf-8")
            stats[str(file_path)] = q_count

    # Write untagged questions
    if untagged:
        untagged_dir = out / "_untagged"
        untagged_path = untagged_dir / "untagged_questions.md"
        logger.info("%d untagged questions -> %s", len(untagged), untagged_path)

        if not dry_run:
            untagged_dir.mkdir(parents=True, exist_ok=True)
            untagged.sort(key=_sort_key)
            header = (
                f"# Untagged Questions\n\n"
                f"These questions could not be matched to a syllabus chapter.\n\n"
                f"**Total:** {len(untagged)}\n\n---\n\n"
            )
            blocks = [header] + [_render_question_md(q) for q in untagged]
            untagged_path.write_text("\n".join(blocks), encoding="utf-8")
        stats[str(untagged_path)] = len(untagged)

    total_files = len([p for p in stats if not p.endswith("untagged_questions.md")])
    logger.info(
        "Wrote %d chapter files across %d subjects",
        total_files,
        len({Path(p).parent.name for p in stats}),
    )
    return stats


def _refresh_chapter_header(file_path: Path) -> None:
    """Re-compute Total Questions / Years Covered / Questions with figures in the file header."""
    content = file_path.read_text(encoding="utf-8")
    years = sorted(set(re.findall(r"^year:\s*(\d+)", content, re.MULTILINE)))
    year_range = (
        f"{years[0]}-{years[-1]}" if len(years) > 1 else (years[0] if years else "")
    )
    q_count = len(re.findall(r"^id:\s*JEE_ADV_", content, re.MULTILINE))
    fig_count = len(re.findall(r"^has_figure:\s*true", content, re.MULTILINE))

    content = re.sub(r"\*\*Total Questions:\*\* \d+", f"**Total Questions:** {q_count}", content)
    content = re.sub(r"\*\*Years Covered:\*\* [^\n]*", f"**Years Covered:** {year_range}", content)
    content = re.sub(r"\*\*Questions with figures:\*\* \d+", f"**Questions with figures:** {fig_count}", content)
    file_path.write_text(content, encoding="utf-8")


def update_chapter_file(
    file_path: str | Path,
    new_questions: list[dict[str, Any]],
) -> int:
    """
    Add new questions to an existing chapter file without duplicating.
    Returns the number of new questions actually added.
    """
    path = Path(file_path)
    existing_ids: set[str] = set()

    if path.exists():
        content = path.read_text(encoding="utf-8")
        existing_ids = set(re.findall(r"^id:\s*(JEE_ADV_\S+)", content, re.MULTILINE))

    to_add = [q for q in new_questions if _build_question_id(q) not in existing_ids]

    if not to_add:
        return 0

    to_add.sort(key=_sort_key)
    path.parent.mkdir(parents=True, exist_ok=True)

    new_blocks = "\n".join(_render_question_md(q) for q in to_add)

    if path.exists():
        existing_content = path.read_text(encoding="utf-8")
        path.write_text(existing_content.rstrip() + "\n\n" + new_blocks + "\n", encoding="utf-8")
    else:
        chapter_id = to_add[0].get("chapter_id", "")
        chapter_title = to_add[0].get("chapter_title", "")
        subject = to_add[0].get("subject", "")
        folder_name = _SUBJECT_FOLDERS.get(subject, subject.capitalize())
        header = (
            f"# {chapter_id} — {chapter_title}\n\n"
            f"**Subject:** {folder_name}  \n\n---\n\n"
        )
        path.write_text(header + new_blocks + "\n", encoding="utf-8")

    return len(to_add)
