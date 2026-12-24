from app.services.gemini_service import generate_response
from app.services.schema_inspector import get_complete_schema
from app.services.sql_validator import validate_sql


def clean_sql(response: str) -> str:
    sql = response.strip()

    if sql.startswith("```"):
        lines = sql.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        sql = "\n".join(lines).strip()

    return sql


def generate_sql(user_question: str) -> str:
    if not user_question or not user_question.strip():
        raise ValueError("User question cannot be empty")

    schema = get_complete_schema()

    prompt = f"""
You are an expert PostgreSQL developer.

Convert the user's question into a PostgreSQL SELECT query.

DATABASE SCHEMA:
{schema}

RULES:
1. Generate only SELECT queries.
2. Use only tables and columns in the schema.
3. Use correct JOIN conditions based on foreign keys.
4. Never generate INSERT, UPDATE, DELETE, DROP,
   ALTER, CREATE or TRUNCATE statements.
5. Do not invent table or column names.
6. Return only SQL without explanations or Markdown fences.

USER QUESTION:
{user_question}
"""

    response = generate_response(prompt)
    sql = clean_sql(response)

    # Validate generated SQL before returning it
    validated_sql = validate_sql(sql)

    return validated_sql
