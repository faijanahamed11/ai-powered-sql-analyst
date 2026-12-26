
import re
from io import BytesIO

import pandas as pd


MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_ROWS = 100_000
MAX_COLUMNS = 100


def clean_column_name(name: str) -> str:
    """Convert CSV column names into safe PostgreSQL identifiers."""

    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    name = re.sub(r"_+", "_", name)
    name = name.strip("_")

    if not name:
        name = "column"

    if name[0].isdigit():
        name = f"col_{name}"

    return name[:63]


def detect_column_type(series: pd.Series) -> str:
    """Infer a conservative PostgreSQL data type."""

    values = series.dropna().astype(str).str.strip()
    values = values[values != ""]

    if values.empty:
        return "TEXT"

    # Detect boolean columns.
    boolean_values = {"true", "false", "yes", "no"}

    if values.str.lower().isin(boolean_values).all():
        return "BOOLEAN"

    # Preserve identifiers with leading zeros.
    has_leading_zero = values.str.match(
        r"^[+-]?0\d+$"
    ).any()

    if has_leading_zero:
        return "TEXT"

    # Detect integer columns.
    if values.str.fullmatch(r"[+-]?\d+").all():
        return "BIGINT"

    # Detect decimal columns.
    numeric_values = pd.to_numeric(values, errors="coerce")

    if numeric_values.notna().all():
        return "DOUBLE PRECISION"

    return "TEXT"


def process_csv(
    filename: str,
    file_content: bytes,
) -> dict:
    """Validate and process CSV content."""

    if not filename.lower().endswith(".csv"):
        raise ValueError("Only CSV files are allowed")

    if not file_content:
        raise ValueError("Uploaded file is empty")

    if len(file_content) > MAX_FILE_SIZE:
        raise ValueError("CSV file exceeds the 10 MB limit")

    try:
        df = pd.read_csv(
            BytesIO(file_content),
            dtype="string",
            encoding="utf-8-sig",
        )
    except UnicodeDecodeError:
        raise ValueError("CSV must use UTF-8 encoding")
    except pd.errors.EmptyDataError:
        raise ValueError("CSV contains no data")
    except pd.errors.ParserError:
        raise ValueError("CSV format is invalid")

    if df.empty:
        raise ValueError("CSV contains no data rows")

    if len(df) > MAX_ROWS:
        raise ValueError("CSV exceeds the 100,000 row limit")

    if len(df.columns) > MAX_COLUMNS:
        raise ValueError("CSV exceeds the 100 column limit")

    if any(pd.isna(column) for column in df.columns):
        raise ValueError("CSV contains an empty column name")

    cleaned_columns = [
        clean_column_name(str(column))
        for column in df.columns
    ]

    if len(cleaned_columns) != len(set(cleaned_columns)):
        raise ValueError(
            "Duplicate column names found after cleaning. "
            "Please rename the columns in your CSV."
        )

    df.columns = cleaned_columns

    metadata = []

    for column in df.columns:
        column_type = detect_column_type(df[column])

        metadata.append({
            "name": column,
            "type": column_type,
            "nullable": bool(df[column].isna().any()),
        })

        # Convert detected numeric and boolean columns.
        if column_type == "BIGINT":
            df[column] = pd.to_numeric(
                df[column],
                errors="coerce",
            ).astype("Int64")

        elif column_type == "DOUBLE PRECISION":
            df[column] = pd.to_numeric(
                df[column],
                errors="coerce",
            )

        elif column_type == "BOOLEAN":
            mapping = {
                "true": True,
                "false": False,
                "yes": True,
                "no": False,
            }

            df[column] = (
                df[column]
                .str.strip()
                .str.lower()
                .map(mapping)
            )

    return {
        "filename": filename,
        "dataframe": df,
        "columns_metadata": metadata,
        "row_count": len(df),
        "column_count": len(df.columns),
    }
