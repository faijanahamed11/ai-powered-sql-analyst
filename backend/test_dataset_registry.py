from app.workspace.manager import get_workspace_datasets

WORKSPACE_ID = "e86d78c6-fec6-4c9d-ae8a-46feb751962f"

print("Checking registered datasets...\n")

datasets = get_workspace_datasets(WORKSPACE_ID)

if not datasets:
    print("No datasets found.")
else:
    for dataset in datasets:
        print("Dataset ID:", dataset["dataset_id"])
        print("Filename:", dataset["original_filename"])
        print("Schema:", dataset["schema_name"])
        print("Table:", dataset["table_name"])
        print("Rows:", dataset["row_count"])
        print("-" * 40)
