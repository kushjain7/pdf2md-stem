# pdf2md (with AI Equation Reconstruction)

A robust, local Python pipeline designed to extract text from heavy Physics/Math PDFs and flawlessly reconstruct garbled equations into perfect LaTeX using AI.

**This repository has been optimized to run locally on Apple Silicon (Mac M1/M2/M3/M4) using `Ollama`**, meaning it is 100% free, private, and has zero rate limits for massive 500+ page books.

## How it Works

The pipeline works in three stages:
1. **Extract:** For digital PDFs, text is extracted with PyMuPDF. For **scanned PDFs** (no or minimal text layer), the tool auto-detects low text and re-runs extraction using **Tesseract OCR** so you get one seamless flow.
2. **Clean & format:** Headers/footers are removed, text is cleaned, and Markdown headings are detected from font size.
3. **Reconstruct (optional):** Garbled equations are sent to an LLM (Ollama or Cloud API) to output correct LaTeX.

---

## 🚀 Quickstart for Mac (Local AI)

If you are on an Apple Silicon Mac (M1-M4), you can run the entire reconstruction pipeline locally without ever touching a paid API.

### 1. Install Ollama and the Model
Download and install [Ollama](https://ollama.com/). Then, open your terminal and download the recommended math/coding model (`qwen2.5-coder:7b`):
```bash
ollama run qwen2.5-coder:7b
```
*(Leave this terminal window open! It runs the server in the background).*

### 2. Install Project Requirements
In a new terminal, navigate to this project folder and install the Python dependencies:
```bash
pip install -r requirements.txt
```

### 3. Run the Pipeline!
Run the CLI tool on your PDF. Because you have Ollama running and no API keys configured, it will automatically connect to your local Ollama server.
```bash
# Example: Extract text and reconstruct equations
pdf2md -i "PG ELECTRONICS.pdf" -o "output_electronics/" --reconstruct
```

---

## ☁️ Quickstart for Cloud APIs (Optional)

If you do not have a Mac/GPU and want to run this using a cloud API (like Gemini, HuggingFace, or NVIDIA), you can use the `.env` fallback.

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
2. Open `.env` and uncomment **ONE** of the API keys (e.g., `GEMINI_API_KEY=AIza...`).
3. Run the script just like normal. It will automatically detect your API key and route the requests to that cloud provider instead of Ollama!
```bash
pdf2md -i "book.pdf" -o "output/" --reconstruct
```

*(Note: Free cloud APIs like Gemini often have strict rate limits. The script has built-in caching and will safely pause/retry if it hits a quota, but this is why Local Ollama is recommended for 300+ page books).*

---

## 📄 OCR for Scanned PDFs

For **scanned** or image-based PDFs (e.g. textbook scans), the pipeline automatically detects when there is very little extractable text and re-runs extraction using **Tesseract OCR**. No extra flags needed.

**Requirements:** Install [Tesseract](https://github.com/tesseract-ocr/tesseract) on your system and ensure `pytesseract` and `Pillow` are installed (`pip install pytesseract Pillow`).

- **Windows:** Download the installer from [UB-Mannheim/tesseract](https://github.com/UB-Mannheim/tesseract/wiki). If Tesseract is not on PATH, set the path in config:
  ```yaml
  # config.yaml or config.default.yaml
  ocr:
    tesseract_cmd: "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
  ```
- **macOS:** `brew install tesseract`
- **Linux:** `sudo apt install tesseract-ocr` (or equivalent)

```bash
# Auto-detect scanned PDF and use OCR (default)
pdf2md -i "scanned_book.pdf" -o output/

# Force OCR even if some text is present
pdf2md -i "scanned_book.pdf" -o output/ --ocr

# Test on first 5 pages only
pdf2md -i "scanned_book.pdf" -o output/ --max-pages 5
```

---

## Advanced Options

```bash
# Just extract text fast (no AI equation reconstruction)
pdf2md --input book.pdf --output output/

# Provide an API key directly via CLI
pdf2md -i book.pdf -o output/ --reconstruct --api-key YOUR_KEY_HERE
```

### Caching and Resuming (run at scale safely)

The pipeline supports **two caches** so you can run large books (500+ pages) and **resume** if anything breaks.

1. **OCR cache** (scanned PDFs): Per-page OCR results are saved under `{output_dir}/.ocr_cache/{pdf_stem}_{pdf_size}/` as `page_0001.json`, `page_0002.json`, etc. If the run stops during OCR, re-run the **same command** (same PDF, same output dir); already-OCR’d pages are loaded from cache and only missing pages are processed.
2. **Reconstruction cache** (equation LLM): When using `--reconstruct`, each reconstructed page is written to `{output_dir}/{stem}_eq_cache.json` after every page. If the run stops during reconstruction, re-run the same command; cached pages are skipped and only remaining pages are sent to the API.

**Resume:** Just run the same command again (same `-i`, `-o`, and flags). No extra `--resume` flag needed.

**Example (full book, autonomous):**
```bash
# Full conversion with OCR + equation reconstruction (set GEMINI_API_KEY in env or use --api-key)
pdf2md -i "Cengage Algebra G. Tewani.pdf" -o "output_algebra/" --reconstruct
```
If it stops at page 300 (OCR) or at page 450 (reconstruction), run the same line again to continue.

### Time per page (typical)

| Phase        | Typical time per page |
|-------------|------------------------|
| OCR (Tesseract, 200 DPI) | ~2–4 s/page |
| Reconstruction (Gemini API) | ~8–12 s/page (only pages with equations) |

Total for a 700-page scanned book with equations: roughly 30–60 min OCR + 60–90 min reconstruction (depending on how many pages have equations and API latency). Logs show `~Xs/page (extract)` and `~Xs/page (reconstruct)` after each run.

### One-command scale run

Run a full book autonomously (e.g. 689 pages). Re-run the same command to resume after any failure.

```bash
# Set API key once (or use --api-key)
export GEMINI_API_KEY=your_key_here

# Full conversion: OCR + cleanup + equation reconstruction
pdf2md -i "Cengage Algebra G. Tewani.pdf" -o "output_algebra/" --reconstruct

# Optional: log to file (e.g. for background run)
pdf2md -i "book.pdf" -o "output/" --reconstruct --log-file conversion.log
```

Or use the helper script (same behaviour, wraps the CLI):

```bash
python scripts/run_scale_conversion.py "path/to/book.pdf" "path/to/output_dir"
python scripts/run_scale_conversion.py "path/to/book.pdf" "path/to/output_dir" --log conversion.log
```

---

## JEE Question Paper Pipeline

The repo also includes a multi-stage pipeline for JEE Advanced PYQ PDFs:

1. PDF → raw Markdown (this extractor)
2. Section splitter (Physics / Chemistry / Math)
3. Question extractor (structured JSON + LaTeX)
4. Chapter/topic tagger (syllabus JSON)
5. Organizer (one `.md` file per syllabus chapter)

```bash
# Process one paper
papers2md -i "path/to/JEE_Adv_2024_1.pdf" -o "path/to/output/" --syllabus "path/to/syllabus_dir"

# Dry run
papers2md -i "path/to/paper.pdf" -o "path/to/output/" --syllabus "path/to/syllabus_dir" --dry-run -v
```

Syllabus JSONs expected: `JEE_Physics_Syllabus.json`, `JEE_Chemistry_Syllabus.json`, `JEE_Math_Syllabus.json`.

---

## BeOrigin workspace layout

When used inside the BeOrigin vault, keep pipeline code in `Tech/` and project I/O separate:

```
Markdown conversion/
  Tech/           ← this repo (pdf2md-stem)
  Input/          ← PDFs, syllabus JSONs (e.g. Input/JEE/Chemistry/NCERT/)
  Output/         ← final converted Markdown only
```

Run book/chapter conversions with `-o` pointing at `Output/...`. Keep caches, logs, and test runs under `Tech/test_runs/`.

---

## API providers

The reconstructor auto-detects provider from key format:

| Key prefix | Provider | Default model |
|------------|----------|---------------|
| `AIza` | Gemini | `gemini-flash-latest` |
| `sk-proj-` / `sk-` | OpenAI | `gpt-4o-mini` |
| `sk-cp-` | MiniMax | `MiniMax-M2.5` |
| `hf_` | HuggingFace | `Qwen/Qwen2.5-72B-Instruct` |
| (none) | Ollama | `qwen2.5-coder:7b` |

If multiple keys are set in `.env`, Gemini is checked first, then OpenAI.
