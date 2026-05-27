"""Generate PDF from reconstructed markdown for comparison."""
import re
import subprocess
import sys
from pathlib import Path

def md_to_html(md_text: str) -> str:
    """Convert markdown with LaTeX to HTML with MathJax."""
    # Simple markdown to HTML conversion
    lines = md_text.split('\n')
    html_lines = []
    in_para = False
    
    for line in lines:
        stripped = line.strip()
        
        # Skip page markers
        if re.match(r'<!-- page: \d+ --\s*>', stripped):
            # Add page break
            page_num = re.search(r'\d+', stripped).group()
            html_lines.append(f'<div class="page-break"><span class="page-label">— Page {page_num} (Original PDF page {int(page_num) + 14}) —</span></div>')
            continue
        
        if stripped == '---':
            continue
            
        # Headers
        if stripped.startswith('### '):
            if in_para:
                html_lines.append('</p>')
                in_para = False
            html_lines.append(f'<h3>{stripped[4:]}</h3>')
            continue
        elif stripped.startswith('## '):
            if in_para:
                html_lines.append('</p>')
                in_para = False
            html_lines.append(f'<h2>{stripped[3:]}</h2>')
            continue
        elif stripped.startswith('# '):
            if in_para:
                html_lines.append('</p>')
                in_para = False
            html_lines.append(f'<h1>{stripped[2:]}</h1>')
            continue
        
        # Empty line = paragraph break
        if stripped == '':
            if in_para:
                html_lines.append('</p>')
                in_para = False
            continue
        
        # Display equations ($$...$$)
        if '$$' in stripped:
            if in_para:
                html_lines.append('</p>')
                in_para = False
            html_lines.append(f'<div class="equation">{stripped}</div>')
            continue
        
        # Regular text
        if not in_para:
            html_lines.append('<p>')
            in_para = True
        html_lines.append(stripped)
    
    if in_para:
        html_lines.append('</p>')
    
    return '\n'.join(html_lines)


def create_pdf(md_path: str, pdf_path: str, page_offset: int = 14):
    """Create PDF from markdown file."""
    md_text = Path(md_path).read_text(encoding='utf-8')
    
    body_html = md_to_html(md_text)
    
    full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>PG Magnetism - Reconstructed Equations</title>
<script>
  MathJax = {{
    tex: {{
      inlineMath: [['$', '$']],
      displayMath: [['$$', '$$']]
    }}
  }};
</script>
<script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
<style>
  body {{
    font-family: 'Georgia', serif;
    max-width: 800px;
    margin: 0 auto;
    padding: 20px;
    font-size: 14px;
    line-height: 1.6;
  }}
  h1 {{ font-size: 22px; color: #333; border-bottom: 2px solid #333; padding-bottom: 5px; }}
  h2 {{ font-size: 18px; color: #444; }}
  h3 {{ font-size: 16px; color: #555; }}
  .equation {{
    text-align: center;
    margin: 15px 0;
    font-size: 16px;
  }}
  .page-break {{
    border-top: 2px solid #ccc;
    margin: 30px 0 20px 0;
    padding-top: 10px;
    text-align: center;
  }}
  .page-label {{
    background: #f0f0f0;
    padding: 3px 10px;
    border-radius: 3px;
    font-size: 11px;
    color: #888;
  }}
  p {{ margin: 8px 0; text-align: justify; }}
  [Figure] {{ color: #999; font-style: italic; }}
</style>
</head>
<body>
<h1>PG Magnetism — Reconstructed Equations (Pages 15-44)</h1>
<p style="color: #666; font-size: 12px;">
  <strong>Page Mapping:</strong> This document covers 30 pages from the original PDF.<br>
  Markdown page 1 = Original PDF page 15, ..., Markdown page 30 = Original PDF page 44.
</p>
{body_html}
</body>
</html>"""
    
    html_path = pdf_path.replace('.pdf', '.html')
    Path(html_path).write_text(full_html, encoding='utf-8')
    print(f"HTML saved: {html_path}")
    print(f"Open the HTML in a browser and use File > Print > Save as PDF to create the PDF.")
    print(f"The HTML uses MathJax to render LaTeX equations.")
    
    return html_path


if __name__ == '__main__':
    html = create_pdf(
        'output_30test/test_30pages_v2.md',
        'output_30test/test_30pages_v2.pdf',
        page_offset=14,
    )
    
    # Also create page mapping
    mapping = "# Page Mapping: Markdown → Original PDF\n\n"
    mapping += "| Markdown Page | Original PDF Page |\n"
    mapping += "|---|---|\n"
    for i in range(1, 31):
        mapping += f"| {i} | {i + 14} |\n"
    
    Path('output_30test/page_mapping.md').write_text(mapping, encoding='utf-8')
    print(f"\nPage mapping: output_30test/page_mapping.md")
