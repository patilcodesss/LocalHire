import json
from google import genai

def draft_job(rough, categories):
    prompt = (
        "Turn this request for local work into a job post. "
        "Return JSON with keys title (under 80 characters), "
        "description (under 600 characters) and category "
        f"(one of {categories}). Do not invent details.\n"
        f"Request: {rough}"
    )
    client = genai.Client()  # reads GEMINI_API_KEY
    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    data = json.loads(response.text)
    category = data.get("category")
    return {
        "title": str(data.get("title", ""))[:80],
        "description": str(data.get("description", ""))[:600],
        "category": category if category in categories else "Other",
    }