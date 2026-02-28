"""Check quality of reconstructed output."""
import re
import sys

with open('output_30test/test_30pages_v2.md', 'r', encoding='utf-8') as f:
    text = f.read()
    lines = text.split('\n')

orphan = 0; garbled = 0; leaked = 0
for s in [l.strip() for l in lines]:
    if re.match(r'^\.{2,3}\s*\(\d+\.\d+\)\s*$', s):
        orphan += 1
    if s.startswith('### ') and re.search(r'41t|4,r', s):
        garbled += 1
    if 'Output the complete' in s or 'FIXED TEXT:' in s:
        leaked += 1

# Count equations
inline_eq = text.count('$') // 2  # rough count
display_eq = text.count('$$') // 2

print(f'Lines: {len(lines)}')
print(f'Approx display equations ($$): {display_eq}')
print(f'Orphan equation numbers: {orphan}')
print(f'Garbled headings (41t etc): {garbled}')
print(f'Leaked prompt text: {leaked}')

# Show sample reconstructed equations
print('\n=== Sample LaTeX equations ===')
eq_pattern = re.compile(r'\$\$(.+?)\$\$', re.DOTALL)
for i, m in enumerate(eq_pattern.finditer(text)):
    if i < 8:
        eq = m.group(1).strip()[:80]
        print(f'  [{i+1}] {eq}')
