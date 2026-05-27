"""
tagger.py — Tag each extracted question with a chapter_id and topic_id from
the JEE syllabus JSONs.

Strategy
--------
1. Load the three syllabus JSONs (Physics, Chemistry, Math).
2. For each question, send its text + the full list of chapters/topics for
   its subject to the LLM, which returns the best-matching chapter_id and topic_id.
3. Cache responses so re-runs are instant.
4. Validate the returned IDs against the syllabus; fall back to chapter-only
   if topic match fails.

Syllabus JSON format (all three files share the same schema):
  {
    "exam": "JEE Physics",
    "chapters": [
      {
        "id": "PHY.01",
        "title": "Units and Measurements",
        "topics": [
          {"id": "PHY.01.01", "title": "Physical quantities", "exam": "both"},
          ...
        ]
      },
      ...
    ]
  }
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("pdf2md.tagger")

# ---------------------------------------------------------------------------
# Syllabus loading and index building
# ---------------------------------------------------------------------------

class SyllabusIndex:
    """In-memory index of all chapters and topics for one subject."""

    def __init__(self, syllabus_path: str | Path) -> None:
        with open(syllabus_path, encoding="utf-8") as f:
            data = json.load(f)
        self.subject_label: str = data.get("exam", "")
        self.chapters: list[dict[str, Any]] = data.get("chapters", [])
        # flat maps for validation
        self._chapter_ids: dict[str, dict] = {c["id"]: c for c in self.chapters}
        self._topic_ids: dict[str, dict] = {}
        for c in self.chapters:
            for t in c.get("topics", []):
                self._topic_ids[t["id"]] = {**t, "chapter_id": c["id"], "chapter_title": c["title"]}

    def chapter_exists(self, cid: str) -> bool:
        return cid in self._chapter_ids

    def topic_exists(self, tid: str) -> bool:
        return tid in self._topic_ids

    def get_chapter(self, cid: str) -> dict | None:
        return self._chapter_ids.get(cid)

    def get_topic(self, tid: str) -> dict | None:
        return self._topic_ids.get(tid)

    def as_prompt_text(self) -> str:
        """Compact representation for LLM prompts."""
        lines = []
        for c in self.chapters:
            lines.append(f"Chapter {c['id']}: {c['title']}")
            for t in c.get("topics", []):
                lines.append(f"  Topic {t['id']}: {t['title']}")
        return "\n".join(lines)


def load_syllabus_indices(syllabus_dir: str | Path) -> dict[str, SyllabusIndex]:
    """
    Load all three syllabus JSONs from a directory.

    Looks in the given directory and also in a 'Syllabus/' subdirectory.
    New canonical path: C:\\Personal\\EdAI\\Features\\AI tutor\\JEE\\Syllabus\\

    Returns dict: {"physics": SyllabusIndex, "chemistry": SyllabusIndex, "math": SyllabusIndex}
    """
    sdir = Path(syllabus_dir)
    # Also check Syllabus/ subdirectory (new canonical location)
    search_dirs = [sdir, sdir / "Syllabus"]

    mapping = {
        "physics": ["JEE_Physics_Syllabus.json"],
        "chemistry": ["JEE_Chemisty_Syllabus.json", "JEE_Chemistry_Syllabus.json"],
        "math": ["JEE_Math_Syllabus.json", "JEE_Mathematics_Syllabus.json"],
    }
    indices: dict[str, SyllabusIndex] = {}
    for subject, filenames in mapping.items():
        found = False
        for search_dir in search_dirs:
            for fname in filenames:
                path = search_dir / fname
                if path.exists():
                    indices[subject] = SyllabusIndex(path)
                    logger.info("Loaded %s syllabus from %s", subject, path)
                    found = True
                    break
            if found:
                break
        if subject not in indices:
            logger.warning("Syllabus not found for %s in %s", subject, sdir)
    return indices


# ---------------------------------------------------------------------------
# LLM-based tagging
# ---------------------------------------------------------------------------

_TAGGING_SYSTEM_PROMPT = """\
You are a JEE expert curriculum mapper. Given a question and a syllabus, \
identify the MOST SPECIFIC chapter and topic that this question tests.

Rules:
- Choose the chapter_id and topic_id that best match the core concept tested.
- If the question spans multiple topics, pick the PRIMARY one.
- Always return valid IDs from the provided syllabus — do not invent new IDs.
- Return ONLY a JSON object with no extra text:
  {"chapter_id": "PHY.05", "chapter_title": "Laws of Motion", "topic_id": "PHY.05.03", "topic_title": "Friction"}
- If you cannot determine the topic but know the chapter, set topic_id to null:
  {"chapter_id": "PHY.05", "chapter_title": "Laws of Motion", "topic_id": null, "topic_title": null}
- If you cannot determine even the chapter, return:
  {"chapter_id": null, "chapter_title": null, "topic_id": null, "topic_title": null}
"""


def _tag_question_llm(
    question: dict[str, Any],
    syllabus: SyllabusIndex,
    *,
    client,
    provider: str,
    model: str,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Call LLM to tag a single question. Returns tag dict."""
    q_text = question.get("text", "")[:800]  # cap for prompt size
    options_text = ""
    if question.get("options"):
        opts = question["options"]
        options_text = "\n".join(f"({k}) {v}" for k, v in opts.items())[:400]

    options_block = ("OPTIONS:\n" + options_text) if options_text else ""
    prompt = (
        "SYLLABUS:\n"
        + syllabus.as_prompt_text()
        + "\n\nQUESTION:\n"
        + q_text
        + ("\n\n" + options_block if options_block else "")
        + "\n\nWhich chapter and topic from the syllabus above does this question belong to?\n"
        "Return ONLY a JSON object as specified.\n"
    )

    for attempt in range(max_retries + 1):
        try:
            if provider == "gemini":
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={
                        "system_instruction": _TAGGING_SYSTEM_PROMPT,
                        "temperature": 0.0,
                        "max_output_tokens": 512,
                        # Disable thinking for Gemini 2.5+ models so tokens go to output
                        "thinking_config": {"thinking_budget": 0},
                    },
                )
                raw = response.text.strip()
            else:
                # Reasoning models (e.g. MiniMax M2.5) use <think> blocks that consume tokens,
                # so allocate more tokens for them (2048 instead of 256).
                max_tok = 2048 if provider == "minimax" else 256
                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _TAGGING_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.0,
                    max_tokens=max_tok,
                )
                raw = response.choices[0].message.content.strip()

            # Strip <think>...</think> reasoning blocks; save block in case we need fallback
            think_match = re.search(r"<think>(.*?)</think>", raw, flags=re.DOTALL)
            raw_after_think = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
            raw = raw_after_think
            # Strip code fences
            raw = re.sub(r"^```[a-z]*\n?|```\s*$", "", raw, flags=re.MULTILINE).strip()
            # Fallback: if empty after stripping think tags, search inside the think block
            if not raw and think_match:
                raw = think_match.group(1).strip()
                raw = re.sub(r"^```[a-z]*\n?|```\s*$", "", raw, flags=re.MULTILINE).strip()
            # Extract the LAST JSON object in the text (model puts answer at end)
            all_matches = list(re.finditer(r"\{[^{}]+\}", raw, re.DOTALL))
            if all_matches:
                raw = all_matches[-1].group(0)
            tag = json.loads(raw)
            return tag

        except Exception as e:
            err = str(e).lower()
            if any(x in err for x in ["429", "rate", "resource_exhausted", "timeout"]):
                wait = 20 * (2 ** attempt)
                if attempt < max_retries:
                    logger.info("Rate limit on tagger, waiting %ds...", wait)
                    time.sleep(wait)
                    continue
            logger.warning("Tagging LLM error: %s", e)
            break

    return {"chapter_id": None, "chapter_title": None, "topic_id": None, "topic_title": None}


def _validate_and_fix_tag(tag: dict[str, Any], syllabus: SyllabusIndex) -> dict[str, Any]:
    """
    Validate LLM-returned IDs against the syllabus.
    Fix mismatches: if chapter_id valid but topic_id invalid, clear topic.
    If chapter_id invalid, try to infer from topic_id.
    """
    if not isinstance(tag, dict):
        return {"chapter_id": None, "chapter_title": None, "topic_id": None, "topic_title": None}
    chapter_id = tag.get("chapter_id")
    topic_id = tag.get("topic_id")

    # Try to fix topic_id if it encodes a valid chapter
    if chapter_id and not syllabus.chapter_exists(chapter_id):
        # Maybe the LLM returned a topic-level ID as chapter_id
        if syllabus.topic_exists(chapter_id):
            t = syllabus.get_topic(chapter_id)
            tag["topic_id"] = chapter_id
            tag["topic_title"] = t["title"]
            tag["chapter_id"] = t["chapter_id"]
            tag["chapter_title"] = t["chapter_title"]
            return tag
        logger.debug("Invalid chapter_id '%s' from LLM", chapter_id)
        tag["chapter_id"] = None
        tag["chapter_title"] = None
        tag["topic_id"] = None
        tag["topic_title"] = None
        return tag

    if chapter_id and syllabus.chapter_exists(chapter_id):
        # Fill chapter title from index
        c = syllabus.get_chapter(chapter_id)
        tag["chapter_title"] = c["title"]

        if topic_id and not syllabus.topic_exists(topic_id):
            logger.debug("Invalid topic_id '%s' for chapter '%s'", topic_id, chapter_id)
            tag["topic_id"] = None
            tag["topic_title"] = None
        elif topic_id and syllabus.topic_exists(topic_id):
            t = syllabus.get_topic(topic_id)
            tag["topic_title"] = t["title"]
            # Make sure topic belongs to the stated chapter
            if t.get("chapter_id") != chapter_id:
                logger.debug("topic_id '%s' belongs to chapter '%s', not '%s'",
                             topic_id, t.get("chapter_id"), chapter_id)
                tag["topic_id"] = None
                tag["topic_title"] = None

    return tag


def tag_questions(
    questions: list[dict[str, Any]],
    syllabus_indices: dict[str, SyllabusIndex],
    *,
    client,
    provider: str = "gemini",
    model: str = "gemini-flash-latest",
    cache: dict[str, Any] | None = None,
    rate_limit_delay: float = 0.5,
) -> list[dict[str, Any]]:
    """
    Tag a list of extracted questions with chapter_id and topic_id.

    Parameters
    ----------
    questions : list of question dicts (output of question_extractor)
    syllabus_indices : dict from load_syllabus_indices()
    client : LLM client
    provider, model : str
    cache : optional dict, mutated in place with tag results
    rate_limit_delay : seconds between API calls

    Returns
    -------
    Same list of questions, each enriched with:
        chapter_id, chapter_title, topic_id, topic_title
    """
    if cache is None:
        cache = {}

    tagged: list[dict[str, Any]] = []
    total = len(questions)

    for idx, question in enumerate(questions):
        subject = question.get("subject", "physics")
        syllabus = syllabus_indices.get(subject)

        if syllabus is None:
            logger.warning("No syllabus loaded for subject '%s'", subject)
            question["chapter_id"] = None
            question["chapter_title"] = None
            question["topic_id"] = None
            question["topic_title"] = None
            tagged.append(question)
            continue

        # Build a stable cache key from question identity
        q_num = question.get("question_number", idx)
        year = question.get("year", "")
        paper = question.get("paper", "")
        src = question.get("source_file", "")
        cache_key = f"tag_{subject}_{src}_{year}_{paper}_Q{q_num}"

        if cache_key in cache:
            logger.info("[%s Q%s] Using cached tag", subject, q_num)
            tag = cache[cache_key]
        else:
            logger.info("[%s Q%s / %d] Tagging with LLM", subject, q_num, total)
            try:
                tag = _tag_question_llm(
                    question, syllabus,
                    client=client, provider=provider, model=model,
                )
                # Ensure tag is always a dict (LLM may return null → None)
                if not isinstance(tag, dict):
                    logger.warning("[%s Q%s] LLM returned non-dict tag (%s), using empty tag", subject, q_num, type(tag))
                    tag = {"chapter_id": None, "chapter_title": None, "topic_id": None, "topic_title": None}
                tag = _validate_and_fix_tag(tag, syllabus)
            except Exception as e:
                logger.warning("[%s Q%s] Tagging error: %s — skipping tag", subject, q_num, e)
                tag = {"chapter_id": None, "chapter_title": None, "topic_id": None, "topic_title": None}
            cache[cache_key] = tag
            time.sleep(rate_limit_delay)

        if isinstance(tag, dict):
            question.update(tag)
        tagged.append(question)

    tagged_count = sum(1 for q in tagged if q.get("chapter_id"))
    logger.info(
        "Tagging complete: %d/%d questions tagged with chapter, %d with topic",
        tagged_count,
        total,
        sum(1 for q in tagged if q.get("topic_id")),
    )
    return tagged
