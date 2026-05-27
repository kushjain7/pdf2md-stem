"""Test MiniMax API connectivity and response format."""
import re
from openai import OpenAI

MINIMAX_KEY = "sk-cp-JbbXxMS0UcHeLxw3JsbgqOrj1DK1pxJuNEUSq6ovvKakyAgeOljoJeOTsnjRseLNLuVuS6qf9TzezUdkXN04JZZrDlvR56nFGbine6DMzysWbz2FhsRjWwk"
MINIMAX_BASE_URL = "https://api.minimax.io/v1"
MODEL = "MiniMax-M2.5"

client = OpenAI(base_url=MINIMAX_BASE_URL, api_key=MINIMAX_KEY)

resp = client.chat.completions.create(
    model=MODEL,
    messages=[
        {"role": "system", "content": "Return ONLY valid JSON. No explanation."},
        {"role": "user", "content": 'Return this exact JSON: [{"question_number": 1, "type": "mcq_single", "text": "What is $\\\\frac{1}{2} + \\\\frac{1}{3}$?", "answer": "A"}]'},
    ],
    max_tokens=200,
    temperature=0.1,
)
raw = resp.choices[0].message.content
print("Raw content (first 300 chars):")
print(repr(raw[:300]))

# Strip <think>...</think> blocks
clean = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
print("\nAfter stripping think tags:")
print(repr(clean[:200]))

import json
try:
    parsed = json.loads(clean)
    print("\nJSON parsed successfully:", parsed)
except Exception as e:
    print("\nJSON parse error:", e)
    # Try to extract array
    m = re.search(r"\[.*\]", clean, re.DOTALL)
    if m:
        parsed = json.loads(m.group(0))
        print("Extracted from array:", parsed)
