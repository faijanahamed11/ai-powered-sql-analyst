import json

from app.services.gemini_service import generate_response


def explain_result(
    question: str,
    sql: str,
    result: dict
) -> str:

    # Send at most 20 rows to Gemini to keep the prompt concise
    result_preview = {
        "columns": result["columns"],
        "rows": result["rows"][:20],
        "row_count": result["row_count"],
        "truncated": result["truncated"]
    }

    prompt = f"""
You are a friendly and professional data analyst.

Explain the SQL query results to the user in simple English.

USER QUESTION:
{question}

SQL QUERY:
{sql}

QUERY RESULTS:
{json.dumps(result_preview, indent=2, default=str)}

INSTRUCTIONS:
1. Directly answer the user's question using the results.
2. Highlight important findings and numbers.
3. Keep the explanation concise and easy to understand.
4. Do not invent facts or numbers.
5. If the results are empty, clearly say no matching records were found.
6. Mention if the returned results were limited or truncated.
7. Do not repeat the SQL query.
"""

    explanation = generate_response(prompt)

    return explanation.strip()
