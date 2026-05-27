"""Generate a small test PDF with known content for verifying pdf2md."""

import fitz  # PyMuPDF

doc = fitz.open()

HEADER_TEXT = "My Book Title — Draft 2024"
FOOTER_TEXT = "Confidential"

def add_page(doc, page_num, blocks):
    """Add a page with header, footer, and content blocks."""
    page = doc.new_page(width=612, height=792)
    # Header
    page.insert_text((50, 30), HEADER_TEXT, fontsize=9, color=(0.5, 0.5, 0.5))
    # Footer
    page.insert_text((50, 770), f"{FOOTER_TEXT} — Page {page_num}", fontsize=9, color=(0.5, 0.5, 0.5))
    
    y = 60
    for text, fontsize, bold in blocks:
        fontname = "helv"  # Helvetica
        page.insert_text((50, y), text, fontsize=fontsize, fontname=fontname)
        y += fontsize + 12


# --- Page 1: Title page ---
add_page(doc, 1, [
    ("Introduction to Artificial Intelligence", 24, True),
    ("A Comprehensive Guide", 16, False),
    ("By Dr. Jane Smith", 12, False),
])

# --- Page 2: Chapter 1 heading + body ---
add_page(doc, 2, [
    ("Chapter 1: What Is AI?", 20, True),
    ("Artificial intelligence (AI) is the simulation of human intelligence", 11, False),
    ("processes by computer systems. These processes include learning,", 11, False),
    ("reasoning, and self-correction. AI can be categorized into narrow AI,", 11, False),
    ("which is designed for a particular task, and general AI, which can", 11, False),
    ("perform any intellectual task that a human can do.", 11, False),
])

# --- Page 3: Continuation + sub-heading ---
add_page(doc, 3, [
    ("The field of AI research was founded at a workshop held on the campus", 11, False),
    ("of Dartmouth College during the summer of 1956.", 11, False),
    ("History of Machine Learning", 16, True),
    ("Machine learning is a subset of AI that provides systems the ability", 11, False),
    ("to automatically learn and improve from experience without being", 11, False),
    ("explicitly programmed.", 11, False),
])

# --- Page 4: Another chapter ---
add_page(doc, 4, [
    ("Chapter 2: Neural Networks", 20, True),
    ("A neural network is a series of algorithms that endeavors to recognize", 11, False),
    ("underlying relationships in a set of data through a process that mimics", 11, False),
    ("the way the human brain operates.", 11, False),
])

# --- Page 5: More body text ---
add_page(doc, 5, [
    ("Deep learning is a subfield of machine learning concerned with", 11, False),
    ("algorithms inspired by the structure and function of the brain called", 11, False),
    ("artificial neural networks. It has dramatically improved the state of", 11, False),
    ("the art in speech recognition, visual object recognition, and many", 11, False),
    ("other domains such as drug discovery and genomics.", 11, False),
])

output_path = "test_samples/sample_textbook.pdf"
import os
os.makedirs("test_samples", exist_ok=True)
doc.save(output_path)
doc.close()
print(f"Created test PDF: {output_path} ({5} pages)")
