from sqlalchemy import text

from app.workspace.csv_processor import process_csv
from app.workspace.storage import store_csv_dataset
from app.database import engine
from app.workspace.manager import get_workspace_datasets


WORKSPACE_ID = "e86d78c6-fec6-4c9d-ae8a-46feb751962f"

sample_csv = """customer_id,customer_name,age,salary,is_active
001,Faijan,23,45000.50,true
002,Aman,25,52000.75,false
003,Rahul,24,48000.00,true
"""

# Step 1: Process CSV
processed = process_csv(
    filename="employees.csv",
    file_content=sample_csv.encode("utf-8"),
)

# Step 2: Store CSV in Supabase
dataset = store_csv_dataset(
    workspace_id=WORKSPACE_ID,
    original_filename=processed["filename"],
    dataframe=processed["dataframe"],
    columns_metadata=processed["columns_metadata"],
)

print("Dataset stored successfully!")
print(dataset)

# Step 3: Verify inserted records
schema = dataset["schema_name"]
table = dataset["table_name"]

with engine.connect() as connection:
    with connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))

        result = connection.execute(
            text(f'SELECT * FROM "{schema}"."{table}"')
        )

        print("\nStored records:")

        for row in result:
            print(dict(row._mapping))

print("\nWorkspace datasets:")

datasets = get_workspace_datasets(WORKSPACE_ID)

for item in datasets:
    print(item)