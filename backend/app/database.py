from sqlalchemy import create_engine
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.exc import SQLAlchemyError

class Settings(BaseSettings):
    DATABASE_URL: str
    READONLY_DATABASE_URL: str
    WORKSPACE_QUERY_DATABASE_URL: str | None = None
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

settings = Settings()

engine = create_engine(
    settings.DATABASE_URL,
    pool_size=5,
    max_overflow=5,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
    connect_args={
        "connect_timeout": 5,
        "options": "-c statement_timeout=10000"
    }
)

# Read-only connection: AI-generated query execution
readonly_engine = create_engine(
    settings.READONLY_DATABASE_URL,
    pool_size=5,
    max_overflow=5,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
    connect_args={
        "connect_timeout": 5,
        "options": "-c statement_timeout=10000 -c default_transaction_read_only=on"
    }
)

def get_db():
    with engine.connect() as connection:
        yield connection

def get_readonly_db():
    with readonly_engine.connect() as connection:
        yield connection
