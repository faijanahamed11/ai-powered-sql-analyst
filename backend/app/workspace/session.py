
import os
import secrets
import hashlib

from fastapi import Request, Response
from sqlalchemy import text

from app.database import engine


COOKIE_NAME = "csv_workspace_session"
WORKSPACE_EXPIRY_HOURS = 24
COOKIE_MAX_AGE = WORKSPACE_EXPIRY_HOURS * 60 * 60

COOKIE_SECURE = (
    os.getenv("COOKIE_SECURE", "false").lower() == "true"
)
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "lax").lower()
if COOKIE_SAMESITE not in ("lax", "strict", "none"):
    COOKIE_SAMESITE = "lax"


def generate_session_token() -> str:
    """Generate a cryptographically secure session token."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Hash the token before storing it in the database."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def set_workspace_cookie(response: Response, token: str) -> None:
    """Set a secure HTTP-only workspace cookie."""
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        path="/",
    )


def clear_workspace_cookie(response: Response) -> None:
    """Expire the workspace cookie in the browser."""
    response.delete_cookie(
        key=COOKIE_NAME,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        path="/",
    )


def get_or_create_workspace(
    request: Request,
    response: Response,
) -> str:
    """
    Retrieve an existing active workspace or create a new one.

    Workspace expiry is extended by 24 hours whenever
    the workspace is accessed.
    """

    token = request.cookies.get(COOKIE_NAME)

    # Try to retrieve the existing workspace.
    if token:
        token_hash = hash_session_token(token)

        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    UPDATE app_private.csv_workspaces
                    SET
                        last_activity_at = NOW(),
                        expires_at = NOW() + INTERVAL '24 hours'
                    WHERE token_hash = :token_hash
                      AND is_active = TRUE
                      AND expires_at > NOW()
                    RETURNING workspace_id
                """),
                {"token_hash": token_hash},
            ).scalar_one_or_none()

        if result:
            set_workspace_cookie(response, token)
            return str(result)

    # No valid workspace found. Create a new one.
    new_token = generate_session_token()
    new_token_hash = hash_session_token(new_token)

    with engine.begin() as connection:
        workspace_id = connection.execute(
            text("""
                INSERT INTO app_private.csv_workspaces (
                    token_hash,
                    expires_at
                )
                VALUES (
                    :token_hash,
                    NOW() + INTERVAL '24 hours'
                )
                RETURNING workspace_id
            """),
            {"token_hash": new_token_hash},
        ).scalar_one()

    set_workspace_cookie(response, new_token)

    return str(workspace_id)


def get_active_workspace_id(
    request: Request,
    response: Response | None = None,
) -> str | None:
    """
    Return the active workspace ID for a valid session cookie, refreshing
    its sliding expiry. Never creates a new workspace.
    """

    token = request.cookies.get(COOKIE_NAME)

    if not token:
        return None

    token_hash = hash_session_token(token)

    with engine.begin() as connection:
        result = connection.execute(
            text("""
                UPDATE app_private.csv_workspaces
                SET
                    last_activity_at = NOW(),
                    expires_at = NOW() + INTERVAL '24 hours'
                WHERE token_hash = :token_hash
                  AND is_active = TRUE
                  AND expires_at > NOW()
                RETURNING workspace_id
            """),
            {"token_hash": token_hash},
        ).scalar_one_or_none()

    if result is None:
        return None

    if response is not None:
        set_workspace_cookie(response, token)

    return str(result)
