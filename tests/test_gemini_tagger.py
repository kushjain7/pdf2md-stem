from google import genai

client = genai.Client(api_key='AIzaSyA8WbqKWXR5KQKbbKePe8qGHoc9IKQsjtg')

long_prompt = "SYLLABUS:\n" + ("Chapter PHY.01: Units\n  Topic PHY.01.01: Physical quantities\n" * 30)
long_prompt += '\nQUESTION:\nA particle moves with velocity 10 m/s.\nReturn ONLY a JSON: {"chapter_id": "PHY.01", "chapter_title": "Units", "topic_id": "PHY.01.01", "topic_title": "Physical quantities"}'

# Test with thinking disabled (budget=0) and higher tokens
print("=== gemini-2.5-flash with thinking disabled ===")
try:
    response = client.models.generate_content(
        model='gemini-2.5-flash',
        contents=long_prompt,
        config={
            'temperature': 0.0,
            'max_output_tokens': 512,
            'thinking_config': {'thinking_budget': 0}
        }
    )
    print(repr(response.text[:200]))
except Exception as e:
    print(f'FAIL: {e}')

print()
print("=== gemini-flash-latest with 512 tokens ===")
try:
    response = client.models.generate_content(
        model='gemini-flash-latest',
        contents=long_prompt,
        config={'temperature': 0.0, 'max_output_tokens': 512}
    )
    print(repr(response.text[:200]))
except Exception as e:
    print(f'FAIL: {e}')
