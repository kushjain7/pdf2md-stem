# pdf2md (with AI Equation Reconstruction)

A robust, local Python pipeline designed to extract text from heavy Physics/Math PDFs and flawlessly reconstruct garbled equations into perfect LaTeX using AI.

**This repository has been optimized to run locally on Apple Silicon (Mac M1/M2/M3/M4) using `Ollama`**, meaning it is 100% free, private, and has zero rate limits for massive 500+ page books.

## How it Works

The pipeline works in two layers to keep things fast and accurate:
1. **Layer 1 (Instant):** Extracts text instantly using PyMuPDF, detects garbled physics equations using regex heuristics, and injects `<!-- EQUATION ... -->` markers into the document.
2. **Layer 2 (AI AI):** Passes those exact equation markers + surrounding context to an LLM (Ollama or Cloud API) to output exact `$$ LaTeX $$`.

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

## Advanced Options

```bash
# Just extract text fast (no AI equation reconstruction)
pdf2md --input book.pdf --output output/

# Provide an API key directly via CLI
pdf2md -i book.pdf -o output/ --reconstruct --api-key YOUR_KEY_HERE
```

### Caching and Resuming
The `--reconstruct` flag automatically saves its progress after every single page using a JSON cache file. If you stop the script or your computer dies, just run the exact same command again—it will instantly load the cached pages and resume right where it left off!
