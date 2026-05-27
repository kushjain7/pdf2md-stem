import fitz, os

base = r"c:\Personal\EdAI\Internal Agents\Markdown conversion\PYQ Conversion\JEE Adv PYQ"

for fname in sorted(os.listdir(base)):
    if not fname.endswith(".pdf"):
        continue
    pdf_path = os.path.join(base, fname)
    try:
        doc = fitz.open(pdf_path)
        page = doc[0]
        text = page.get_text().strip()
        kind = "TEXT  " if len(text) > 100 else "SCANNED"
        print(f"{fname:<30} {kind} ({len(text)} chars)")
    except Exception as e:
        print(f"{fname}: ERROR - {e}")
