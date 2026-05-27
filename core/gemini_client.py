import os
from google import genai



API_KEY = os.getenv("GEMINI_API_KEY", "AIzaSyAx8bFYEYJeilnJFgm67fQcqd8bphHhFHs")
client = genai.Client(api_key=API_KEY)
def gemini(prompt):
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt
    )
    return response
