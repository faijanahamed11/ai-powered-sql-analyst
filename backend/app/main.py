import logging
import os

from fastapi import FastAPI, Depends, Request, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from app.services.result_explainer import explain_result
from fastapi.middleware.cors import CORSMiddleware

from app.services.schema_inspector import get_complete_schema
from app.services.sql_generator import generate_sql
from app.services.query_executor import execute_sql
from app.services.sql_validator import SQLValidationError
from app.database import get_db

from app.workspace.session import get_or_create_workspace
from app.workspace.routes import router as workspace_router


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


def _cors_origins() -> list[str]:
    configured = os.getenv("CORS_ORIGINS", "http://localhost:5173")
    return [
        origin.strip().rstrip("/")
        for origin in configured.split(",")
        if origin.strip()
    ]


app = FastAPI(
    title="AI SQL Data Analyst Assistant"
)
app.include_router(workspace_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


@app.get("/")
def home():
    return {
        "message": "AI SQL Analyst API is running"
    }


@app.get("/health/db")
def check_database(db: Connection = Depends(get_db)):
    result = db.execute(text("SELECT 1"))
    return {
        "database": "connected",
        "test_result": result.scalar()
    }


@app.get("/schema")
def get_schema():
    return get_complete_schema()


@app.post("/ask")
def ask_question(request: AskRequest):
    try:
        sql = generate_sql(request.question)

        result = execute_sql(sql)

        explanation = explain_result(
            question=request.question,
            sql=sql,
            result=result
        )

        return {
            "question": request.question,
            "generated_sql": sql,
            "columns": result["columns"],
            "rows": result["rows"],
            "row_count": result["row_count"],
            "truncated": result["truncated"],
            "explanation": explanation
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    except SQLValidationError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )
    

@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(
    request: Request,
    exc: SQLAlchemyError
):
    logger.exception("Database error while handling %s %s", request.method, request.url.path)

    return JSONResponse(
        status_code=503,
        content={
            "detail": "Database connection unavailable"
        }
    )

@app.post("/workspace")
def create_or_restore_workspace(
    request: Request,
    response: Response,
):
    workspace_id = get_or_create_workspace(request, response)

    return {
        "message": "Workspace is ready",
        "workspace_id": workspace_id,
        "status": "active",
        "expires_in_hours": 24,
    }
