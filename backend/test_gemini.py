from app.services.gemini_service import generate_response

print("Sending request to Gemini...")

try:
    answer = generate_response(
        "Explain SQL JOIN in simple language with one example."
    )
    print("\nGemini Response:\n")
    print(answer)

except Exception as error:
    print("\nGemini request failed:")
    print(type(error).__name__, str(error))