import sys
import os
import re
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdf2md.equation_reconstructor import reconstruct_equations
from generate_pdf import create_pdf
import time

HF_KEY = os.environ.get('HF_TOKEN', '')
MODELS_TO_TEST = [
    "Qwen/Qwen2.5-72B-Instruct",      # Large but accurate
    "Qwen/Qwen2.5-Coder-32B-Instruct", # Medium, good at code/math
    "meta-llama/Llama-3.1-8B-Instruct" # Small & fast
]

def get_first_10_equation_pages(md_text):
    # Split by actual page markers
    parts = re.split(r'(<!-- page: \d+ --\s*>)', md_text)
    
    sample_md = ''
    eq_pages_found = 0
    
    # We need parts[0] which is meta info, then pairs of (marker, content)
    sample_md += parts[0]
    
    for i in range(1, len(parts), 2):
        marker = parts[i]
        content = parts[i+1]
        
        # Super simple check for equations
        if re.search(r'\.\.\.\s*\(\d+\.\d+\)', content) or re.search(r'41t|4,r|µ[,.]', content):
            eq_pages_found += 1
            sample_md += marker + content
        
        if eq_pages_found >= 5: # Just get 5 pages to save time
            break
            
    return sample_md

def main():
    md_text = Path('output_electronics/PG ELECTRONICS.md').read_text(encoding='utf-8')
    sample_text = get_first_10_equation_pages(md_text)
    
    # Split the sample text back into 10 separate pages so we can time them individually
    pages = re.split(r'(<!-- page: \d+ --\s*>)', sample_text)
    page_blocks = []
    # pages[0] is meta.
    for i in range(1, len(pages), 2):
        page_blocks.append(pages[0] + "\n" + pages[i] + pages[i+1])
        
    print(f"Loaded {len(page_blocks)} pages for testing.", flush=True)
    
    # Loop over the models to find the fastest
    for model in MODELS_TO_TEST:
        print(f"\n==============================================", flush=True)
        print(f"Testing Model: {model}", flush=True)
        print(f"==============================================", flush=True)
        
        full_result = []
        start_time = time.time()
        success = True
        
        # Test just 1 page first to check cold start
        try:
            print("  Warming up (Page 1)... ", end="", flush=True)
            t0 = time.time()
            res = reconstruct_equations(page_blocks[0], api_key=HF_KEY, model=model, rate_limit_delay=0)
            print(f"done in {time.time()-t0:.2f}s", flush=True)
            full_result.append(res)
            
            # Now run next 4 pages to get an avg speed (5 pages total to save time)
            for i in range(1, min(5, len(page_blocks))):
                print(f"  Page {i+1}... ", end="", flush=True)
                t0 = time.time()
                res = reconstruct_equations(page_blocks[i], api_key=HF_KEY, model=model, rate_limit_delay=0)
                print(f"done in {time.time()-t0:.2f}s", flush=True)
                full_result.append(res)
                
            elapsed = time.time() - start_time
            print(f"SUCCESS for {model}! Took {elapsed:.2f} seconds total.", flush=True)
            
            out_file = f"output_electronics/test_{model.split('/')[-1]}.md"
            Path(out_file).write_text("\n\n".join(full_result), encoding='utf-8')
            
            # Generate PDF for visual check
            pdf_file = out_file.replace('.md', '.pdf')
            try:
                create_pdf(out_file, pdf_file, page_offset=0)
                print(f"Generated preview: {pdf_file}", flush=True)
            except Exception as e:
                print(f"Could not generate PDF: {e}", flush=True)
                
        except Exception as e:
            print(f"\nFAILED: {e}", flush=True)

if __name__ == '__main__':
    main()
