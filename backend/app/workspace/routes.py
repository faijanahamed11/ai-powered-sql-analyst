
import logging

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.services.result_explainer import explain_result
from app.workspace.session import (
    get_active_workspace_id,
    get_or_create_workspace,
)
from app.workspace.csv_processor import process_csv
from app.workspace.storage import store_csv_dataset
from app.workspace.schema_inspector import get_workspace_schema
from app.workspace.sql_generator import generate_workspace_sql
from app.workspace.sql_validator import WorkspaceSQLValidationError
from app.workspace.query_executor import (
    WorkspaceQueryError,
    WorkspaceQueryTimeoutError,
    execute_workspace_sql,
)


logger = logging.getLogger(__name__)


class WorkspaceAskRequest(BaseModel):
    question: str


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

        # Read at most 10 MB + 1 byte.
        file_content = file.file.read(10 * 1024 * 1024 + 1)

        # Process and validate CSV.
        processed = process_csv(
            filename=file.filename,
            file_content=file_content,
        )

        # Store records in Supabase.
        dataset = store_csv_dataset(
            workspace_id=workspace_id,
            original_filename=processed["filename"],
            dataframe=processed["dataframe"],
            columns_metadata=processed["columns_metadata"],
        )

        return {
            "message": "CSV uploaded successfully",
            "workspace_id": workspace_id,
            "dataset": dataset,
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="CSV upload failed. Please try again.",
        )

    finally:
        file.file.close()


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

        return {
            "question": body.question,
            "generated_sql": sql,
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
