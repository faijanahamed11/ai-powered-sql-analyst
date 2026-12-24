# from google import genai
# from google.genai import types

# from app.database import settings


# def generate_response(prompt: str) -> str:
#     if not settings.GEMINI_API_KEY:
#         raise ValueError("Gemini API key is not configured")

#     client = genai.Client(
#         api_key=settings.GEMINI_API_KEY,
#         http_options=types.HttpOptions(timeout=20000),
#     )

#     response = client.interactions.create(
#         model=settings.GEMINI_MODEL,
#         input=prompt,
#         store=False,
#         timeout=25,
#     )

#     return response.output_text


from google import genai
from google.genai import types

from app.database import settings


def generate_response(prompt: str) -> str:
    if not settings.GEMINI_API_KEY:
        raise ValueError("Gemini API key is not configured")

    client = genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=20000),
    )

    response = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            max_output_tokens=300,
        ),
    )

    if not response.text:
        raise RuntimeError("Gemini returned an empty response")

    return response.text
