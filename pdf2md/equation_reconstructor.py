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
You are a physics/math equation expert. You receive Markdown text extracted \
from a physics textbook PDF. The PDF-to-text extraction garbles equations and \
produces diagram artifacts (random dots, dashes, symbols).

YOUR TASK: Return the COMPLETE page text with these fixes applied:

1. EQUATIONS: Replace ALL garbled equations with correct LaTeX.
   - Use $...$ for inline equations and $$...$$ for display equations.
   - Include equation numbers inside the LaTeX: e.g. $$F = ma \\quad \\text{...(4.6)}$$
   - REMOVE any standalone orphan equation number lines like "... (4.6)" since \
     you already included the number in the LaTeX.

2. DIAGRAM ARTIFACTS: Lines of random dots, dashes, symbols, apostrophes, \
   or meaningless characters (like "..------- ------~") are artifacts from \
   figures/diagrams in the PDF. REMOVE them entirely.

3. GARBLED HEADINGS: If a heading like "### 41t r 2" is actually a garbled \
   equation, convert it to a display equation $$...$$ instead.

4. NON-EQUATION TEXT: Keep ALL prose/explanatory text EXACTLY as-is. \
   Do not rephrase, summarize, or reorganize.

Common garbling patterns:
- "41t" "4,r" "4nr" "4rc" → 4π
- "µ," "µ." "µo" → μ₀
- "oc" → ∝ (proportional)
- "r'" "r 2" "r2" → r²
- "sin 0" → sinθ, "cos 0" → cosθ
- "e 0" "e," → ε₀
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

        # Remove garbled headings that are just noise
        if stripped.startswith('### ') and len(stripped) < 30:
            heading_text = stripped[4:].strip()
            # If heading is mostly punctuation or garbled, drop it
            alpha_ratio = sum(1 for c in heading_text if c.isalpha()) / max(len(heading_text), 1)
            if alpha_ratio < 0.3 and len(heading_text) > 3:
                continue

        cleaned.append(line)

    # Remove excessive blank lines (3+ consecutive → 2)
    result = '\n'.join(cleaned)
    result = re.sub(r'\n{4,}', '\n\n\n', result)

    return result.strip()


def reconstruct_page(
    page_text: str,
    *,
    client,
    provider: str = "huggingface",
    model: str = "Qwen/Qwen2.5-72B-Instruct",
    max_retries: int = 3,
) -> str:
    """Reconstruct equations in a single page of Markdown text."""
    if not _has_likely_equations(page_text):
        return page_text

    prompt = f"""\
Fix all garbled equations in this physics textbook page.
- Replace garbled equations with correct LaTeX ($...$ inline, $$...$$ display)
- Remove diagram artifacts (random dots, dashes, symbols)
- Remove standalone equation number lines (include numbers inside the LaTeX)
- Keep all prose text exactly as-is

PAGE TEXT:
{page_text}

FIXED TEXT:"""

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
                # Ollama, NVIDIA / other OpenAI-compatible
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

            # Post-process to clean residual issues
            result = _post_process(result)

            # Sanity check
            if len(result) < len(page_text) * 0.15:
                logger.warning("LLM output too short (%.0f%% of input), keeping original",
                               len(result) / len(page_text) * 100)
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
    """Quick check if a page likely contains garbled equations."""
    indicators = [
        r'\.\.\.\s*\(\d+\.\d+\)',
        r'41t|4,r|4nr',
        r'µ[,.]',
        r'\boc\b',
        r'sin\s*0|cos\s*0',
        r'[=]\s*.*[/]\s*.*r\s*[\'2]',
    ]
    combined = '|'.join(indicators)
    matches = re.findall(combined, text)
    return len(matches) >= 2


def reconstruct_equations(
    md_text: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    rate_limit_delay: float = 1.0,
    cache_file: str | None = None,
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
    """
    key = (api_key
           or os.environ.get("HF_TOKEN")
           or os.environ.get("NVIDIA_API_KEY")
           or os.environ.get("GEMINI_API_KEY"))
    
    provider = _detect_provider(key)
    
    if provider != "ollama" and not key:
        raise ValueError(
            "No API key. Pass --api-key or set HF_TOKEN / NVIDIA_API_KEY / GEMINI_API_KEY env var."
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
        "huggingface": "Qwen/Qwen2.5-72B-Instruct",
        "nvidia": "moonshotai/kimi-k2.5",
        "gemini": "gemini-2.5-flash",
        "ollama": "qwen2.5-coder:7b",
    }
    use_model = model or default_models.get(provider, "qwen2.5-coder:7b")

    # Create client
    if provider == "gemini":
        from google import genai
        client = genai.Client(
            api_key=key,
            http_options={'timeout': 60000}  # 60s timeout so it doesn't hang forever
        )
    elif provider == "huggingface":
        from huggingface_hub import InferenceClient
        client = InferenceClient(token=key)
    elif provider == "ollama":
        from openai import OpenAI
        client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")
    else:
        from openai import OpenAI
        base_urls = {"nvidia": "https://integrate.api.nvidia.com/v1"}
        client = OpenAI(base_url=base_urls[provider], api_key=key)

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

            if _has_likely_equations(page_text):
                pages_with_equations += 1
                page_num = re.search(r'\d+', marker).group()
                
                if page_num in cache:
                    logger.info("[Page %s] Using cached reconstruction", page_num)
                    fixed = cache[page_num]
                else:
                    api_calls += 1
                    logger.info("[Page %s] Reconstructing equations (API call #%d)",
                                page_num, api_calls)

                    fixed = reconstruct_page(
                        page_text,
                        client=client,
                        provider=provider,
                        model=use_model,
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
        else:
            reconstructed_parts.append(part)
            i += 1

    logger.info(
        "Reconstruction complete: %d/%d pages had equations, %d API calls made",
        pages_with_equations, pages_processed, api_calls,
    )

    return ''.join(reconstructed_parts)
