#!/usr/bin/env python3
"""
Autonomous scale conversion: one PDF → full Markdown with OCR + equation reconstruction.

Runs the same pipeline as `pdf2md -i PDF -o OUT --reconstruct`. Uses OCR cache and
reconstruction cache; re-run the same command to resume after a crash.

Usage:
  python scripts/run_scale_conversion.py "path/to/book.pdf" "path/to/output_dir"
  python scripts/run_scale_conversion.py "path/to/book.pdf" "path/to/output_dir" --log conversion.log

Requires: GEMINI_API_KEY (or HF_TOKEN / NVIDIA_API_KEY) in environment for --reconstruct.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description="Full scale conversion: PDF → Markdown (OCR + reconstruct)")
    ap.add_argument("pdf", type=Path, help="Input PDF path")
    ap.add_argument("output_dir", type=Path, help="Output directory for .md and caches")
    ap.add_argument("--log", default=None, help="Optional log file path (appended)")
    ap.add_argument("--max-pages", type=int, default=None, help="Limit to first N pages (for testing)")
    ap.add_argument("--no-reconstruct", action="store_true", help="Skip equation reconstruction")
    args = ap.parse_args()

    pdf_path = args.pdf.resolve()
    output_dir = args.output_dir.resolve()
    if not pdf_path.is_file():
        print("Error: PDF not found:", pdf_path, file=sys.stderr)
        sys.exit(1)

    cmd = [
        sys.executable, "-m", "pdf2md.cli",
        "-i", str(pdf_path),
        "-o", str(output_dir),
    ]
    if not args.no_reconstruct:
        cmd.append("--reconstruct")
    if args.max_pages:
        cmd.extend(["--max-pages", str(args.max_pages)])

    if args.log:
        with open(args.log, "a", encoding="utf-8") as f:
            f.write(f"\n{'='*60}\nRunning: {' '.join(cmd)}\n{'='*60}\n")
        proc = subprocess.run(cmd, stdout=open(args.log, "a", encoding="utf-8"), stderr=subprocess.STDOUT)
    else:
        proc = subprocess.run(cmd)

    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
