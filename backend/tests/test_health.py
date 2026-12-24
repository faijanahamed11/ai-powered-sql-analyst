
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.main import app
from app.database import get_db


client = TestClient(app)


def test_home():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "message": "AI SQL Analyst API is running"
    }


def test_database_connection():
    response = client.get("/health/db")

    assert response.status_code == 200
    assert response.json()["database"] == "connected"
    assert response.json()["test_result"] == 1


def test_database_unavailable():

    def failing_db():
        raise SQLAlchemyError("Simulated database failure")
        yield

    app.dependency_overrides[get_db] = failing_db

    try:
        response = client.get("/health/db")

        assert response.status_code == 503
        assert response.json() == {
            "detail": "Database connection unavailable"
        }

    finally:
        app.dependency_overrides.clear()
