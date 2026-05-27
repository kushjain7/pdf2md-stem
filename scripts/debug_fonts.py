import fitz
doc = fitz.open(r"C:\Personal\EdAI\Features\AI tutor\JEE\Physics\Ashish Arora\Data\Text\Books\Physics Galaxy\PG MAGNETISM.pdf")
page = doc[15]  # Page 16 - Biot Savart's Law
blocks = page.get_text("dict")["blocks"]
for i, blk in enumerate(blocks):
    if blk["type"] != 0:
        continue
    for line in blk["lines"]:
        for span in line["spans"]:
            text = span["text"].strip()
            if not text:
                continue
            font = span["font"]
            size = span["size"]
            # Show spans with math-like content or unusual fonts
            has_math = any(c in text for c in "µπ∫∑∂√±×÷≈≠≤≥∝∞∇αβγδεθλφψω")
            has_garbled = any(ord(c) > 0x2000 for c in text)
            if has_math or has_garbled or "Symbol" in font or "CM" in font or "Math" in font or "Italic" in font:
                print(f"Font: {font:30s} Size: {size:5.1f} Text: {text[:80]}")
