import os

from fastapi import HTTPException, Request, status


APP_USER = os.getenv("APP_USER", "demo")
APP_PASSWORD = os.getenv("APP_PASSWORD", "demo")


def check_credentials(username: str, password: str) -> bool:
    return username == APP_USER and password == APP_PASSWORD


def require_user(request: Request) -> str:
    user = request.session.get("user")

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    return user