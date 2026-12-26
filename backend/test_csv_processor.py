
from app.workspace.csv_processor import process_csv

sample_csv = """customer_id,customer_name,age,salary,is_active
001,Faijan,23,45000.50,true
002,Aman,25,52000.75,false
003,Rahul,24,48000.00,true
"""

result = process_csv(
    filename="employees.csv",
    file_content=sample_csv.encode("utf-8"),
)

print("Filename:", result["filename"])
print("Total rows:", result["row_count"])
print("Total columns:", result["column_count"])

print("\nColumn metadata:")
for column in result["columns_metadata"]:
    print(column)

print("\nCSV data:")
print(result["dataframe"])
