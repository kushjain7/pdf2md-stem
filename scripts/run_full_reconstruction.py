import logging
import sys
import os
from pathlib import Path

# Add project root to sys.path so we can import pdf2md
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pdf2md.equation_reconstructor import reconstruct_equations

# Setup logging to both console and file
logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s %(message)s', 
    datefmt='%H:%M:%S',
    handlers=[
        logging.FileHandler("output_reconstruct/reconstruction_log.txt", mode='a', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
md_path = Path('output_reconstruct/PG MAGNETISM.md')
out_path = Path('output_reconstruct/PG MAGNETISM_Final.md')
cache_path = 'output_reconstruct/PG MAGNETISM_cache.json'

def main():
    logging.info("===============================================")
    logging.info("Starting Full PDF Reconstruction")
    logging.info("Input: %s", md_path)
    logging.info("Output: %s", out_path)
    logging.info("Cache: %s", cache_path)
    logging.info("===============================================")
    
    md_text = md_path.read_text(encoding='utf-8')
    logging.info("Loaded markdown: %d characters", len(md_text))
    
    # We use a 2.0 second delay which is well within Gemini 2.5 Flash's 15 RPM free tier limit
    # Any 429s are automatically handled by the exponential backoff inside equation_reconstructor.py
    # Progress is saved to cache_path after every processed page.
    result = reconstruct_equations(
        md_text, 
        api_key=GEMINI_KEY, 
        rate_limit_delay=2.0,
        cache_file=cache_path
    )
    
    out_path.write_text(result, encoding='utf-8')
    logging.info("FINISHED! Wrote final reconstructed markdown to: %s", out_path)

if __name__ == '__main__':
    main()
