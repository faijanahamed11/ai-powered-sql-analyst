from app.services.sql_generator import generate_sql

question = "Show the top 5 customers by total spending."

print("User question:", question)
print("\nGenerating SQL...\n")

try:
    sql = generate_sql(question)

    print("Generated SQL:\n")
    print(sql)

except Exception as error:
    print("Error:", type(error).__name__, str(error))
