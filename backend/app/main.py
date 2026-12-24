from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from app.services.schema_inspector import get_complete_schema

from app.database import get_db


app = FastAPI(
    title="AI SQL Data Analyst Assistant"
)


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


@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(
    request: Request,
    exc: SQLAlchemyError
):
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Database connection unavailable"
        }
    )


