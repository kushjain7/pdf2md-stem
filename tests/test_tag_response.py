"""Test what MiniMax returns for a tagging request."""
import re
import json
from openai import OpenAI

client = OpenAI(
    base_url="https://api.minimax.io/v1",
    api_key="sk-cp-JbbXxMS0UcHeLxw3JsbgqOrj1DK1pxJuNEUSq6ovvKakyAgeOljoJeOTsnjRseLNLuVuS6qf9TzezUdkXN04JZZrDlvR56nFGbine6DMzysWbz2FhsRjWwk"
)

resp = client.chat.completions.create(
    model="MiniMax-M2.5",
    messages=[
        {"role": "system", "content": 'You are a JEE expert. Return ONLY a JSON object:\n  {"chapter_id": "PHY.08", "chapter_title": "Thermodynamics", "topic_id": "PHY.08.08", "topic_title": "Adiabatic process"}'},
        {"role": "user", "content": "Question: One mole of gas expands adiabatically. Ratio of specific heats is gamma. Which chapter?"},
    ],
    temperature=0.0,
    max_tokens=1024,
)

raw = resp.choices[0].message.content
print("RAW CONTENT:")
print(repr(raw[:500]))
print()

think_match = re.search(r"<think>(.*?)</think>", raw, flags=re.DOTALL)
after_think = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
print("AFTER STRIPPING THINK:")
print(repr(after_think[:200]))
print()

if not after_think and think_match:
    print("Fallback: searching inside think block")
    think_content = think_match.group(1)
    print(repr(think_content[:200]))
    obj_match = re.search(r"\{[^{}]+\}", think_content, re.DOTALL)
    if obj_match:
        print("Found JSON in think block:", obj_match.group(0))
        print(json.loads(obj_match.group(0)))
else:
    obj_match = re.search(r"\{[^{}]+\}", after_think, re.DOTALL)
    if obj_match:
        print("Parsed:", json.loads(obj_match.group(0)))
