
import logging

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.database import engine
from app.services.result_explainer import explain_result
from app.workspace.cleanup import clear_active_workspace
from app.workspace.session import (
    clear_workspace_cookie,
    get_active_workspace_id,
    get_or_create_workspace,
)
from app.workspace.csv_processor import MAX_FILE_SIZE, process_csv
from app.workspace.manager import get_workspace_datasets
from app.workspace.storage import store_csv_dataset
from app.workspace.schema_inspector import get_workspace_schema
from app.workspace.sql_generator import generate_workspace_sql
from app.workspace.sql_validator import (
    WorkspaceSQLValidationError,
    build_table_display_names,
    format_validated_sql_for_display,
)
from app.workspace.query_executor import (
    WorkspaceQueryError,
    WorkspaceQueryTimeoutError,
    execute_workspace_sql,
)


logger = logging.getLogger(__name__)


class WorkspaceAskRequest(BaseModel):
    question: str


MAX_QUESTION_LENGTH = 1000

router = APIRouter(
    prefix="/workspace",
    tags=["Workspace"],
)


@router.post("/upload")
def upload_csv(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
):
    try:
        # Identify the workspace using the HttpOnly cookie.
        workspace_id = get_or_create_workspace(
            request,
            response,
        )

        # Validate filename.
        if not file.filename:
            raise ValueError("Filename is required")

        # Read at most 10 MB + 1 byte (process_csv rejects oversize).
        file_content = file.file.read(MAX_FILE_SIZE + 1)

        # Process and validate CSV.
        processed = process_csv(
            filename=file.filename,
            file_content=file_content,
        )

        # Quota checks, DDL, inserts, grants, and registration are atomic.
        with engine.begin() as connection:
            dataset = store_csv_dataset(
                workspace_id=workspace_id,
                original_filename=processed["filename"],
                dataframe=processed["dataframe"],
                columns_metadata=processed["columns_metadata"],
                file_size_bytes=len(file_content),
                connection=connection,
            )

        # Return only user-facing dataset details; never expose internal
        # workspace UUID, schema names, or generated table names.
        return {
            "message": "CSV uploaded successfully",
            "dataset": {
                "dataset_id": dataset["dataset_id"],
                "filename": dataset["filename"],
                "row_count": dataset["row_count"],
                "columns": dataset["columns_metadata"],
            },
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except SQLAlchemyError:
        raise

    except Exception:
        logger.exception("Unexpected CSV upload failure")
        raise HTTPException(
            status_code=500,
            detail="CSV upload failed. Please try again.",
        )

    finally:
        file.file.close()


@router.delete("")
def delete_workspace(
    request: Request,
    response: Response,
):
    """Clear only the workspace identified by the current HttpOnly cookie."""

    workspace_id = get_active_workspace_id(request)

    if not workspace_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "Workspace session is missing or expired. Nothing to clear."
            ),
        )

    try:
        clear_active_workspace(workspace_id)
    except Exception:
        logger.exception(
            "Workspace cleanup failed (workspace=%s)",
            workspace_id,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "Workspace cleanup failed. Please try again in a moment."
            ),
        )

    clear_workspace_cookie(response)

    return {
        "message": "Workspace cleared successfully",
        "status": "cleared",
    }


@router.get("/datasets")
def list_workspace_datasets(
    request: Request,
    response: Response,
):
    """List only the registered datasets for the current cookie session."""

    workspace_id = get_active_workspace_id(request, response)

    if not workspace_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "Workspace session is missing or expired. Please start a "
                "workspace and upload CSV files."
            ),
        )

    raw_datasets = get_workspace_datasets(workspace_id)
    datasets = []
    used_bytes = 0

    for dataset in raw_datasets:
        columns = dataset["columns_metadata"] or []
        used_bytes += int(dataset.get("file_size_bytes") or 0)

        datasets.append({
            "dataset_id": str(dataset["dataset_id"]),
            "filename": dataset["original_filename"],
            "row_count": dataset["row_count"],
            "columns": [
                {
                    "name": column["name"],
                    "type": column["type"],
                    "nullable": bool(column.get("nullable", True)),
                }
                for column in columns
            ],
            "created_at": dataset["created_at"],
        })

    return {
        "datasets": datasets,
        "quota": {
            "max_files": 10,
            "max_file_bytes": MAX_FILE_SIZE,
            "max_total_bytes": 50 * 1024 * 1024,
            "file_count": len(datasets),
            "used_bytes": used_bytes,
        },
    }


@router.post("/ask")
def ask_workspace_question(
    request: Request,
    response: Response,
    body: WorkspaceAskRequest,
):
    workspace_id = get_active_workspace_id(request, response)

    if not workspace_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "Workspace session is missing or expired. Please start a "
                "workspace and upload CSV files."
            ),
        )

    if len(body.question) > MAX_QUESTION_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Question is too long (maximum {MAX_QUESTION_LENGTH} characters)."
            ),
        )

    try:
        workspace_schema = get_workspace_schema(workspace_id)
    except ValueError:
        logger.warning("Invalid workspace metadata (workspace=%s)", workspace_id)
        raise HTTPException(
            status_code=400,
            detail="Workspace metadata is unavailable. Please start a new workspace.",
        )

    if not workspace_schema["tables"]:
        raise HTTPException(
            status_code=400,
            detail="No CSV datasets uploaded in this workspace yet.",
        )

    try:
        sql = generate_workspace_sql(
            body.question,
            workspace_schema,
        )

        result = execute_workspace_sql(
            sql,
            workspace_id,
            workspace_schema["allowlist"],
        )

        explanation = explain_result(
            question=body.question,
            sql=sql,
            result=result,
        )

        # Display only sanitized, validated SQL (never raw Gemini output or
        # internal workspace schema/table names).
        generated_sql = format_validated_sql_for_display(
            result["generated_sql"],
            workspace_schema["allowlist"],
            build_table_display_names(workspace_schema["tables"]),
        )

        return {
            "question": body.question,
            "generated_sql": generated_sql,
            "columns": result["columns"],
            "rows": result["rows"],
            "row_count": result["row_count"],
            "truncated": result["truncated"],
            "explanation": explanation,
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except WorkspaceSQLValidationError as error:
        logger.warning(
            "Generated workspace SQL rejected (workspace=%s, reason=%s)",
            workspace_id,
            str(error),
        )
        raise HTTPException(
            status_code=400,
            detail=(
                "Generated SQL could not be validated for this workspace. "
                "Please rephrase your question."
            ),
        )

    except WorkspaceQueryTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail=str(error),
        )

    except WorkspaceQueryError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except SQLAlchemyError:
        raise

    except Exception as error:
        logger.warning(
            "Workspace ask failed (workspace=%s, error=%s)",
            workspace_id,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="AI service is temporarily unavailable. Please try again later.",
        )
