import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import ExpiredSignatureError, InvalidTokenError

from app.config import settings

JWT_ALGORITHM = "HS256"
MAX_USER_ID_LENGTH = 255

bearer_scheme = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="JWT signed with HS256. The `sub` claim is the authenticated user id.",
)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers=_UNAUTHORIZED_HEADERS,
    )


def decode_access_token(token: str) -> str:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except ExpiredSignatureError as exc:
        raise unauthorized("Token has expired") from exc
    except InvalidTokenError as exc:
        raise unauthorized("Invalid token") from exc

    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise unauthorized("Invalid token")

    user_id = subject.strip()
    if not user_id or len(user_id) > MAX_USER_ID_LENGTH:
        raise unauthorized("Invalid token")
    return user_id


async def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    if not credentials.credentials:
        raise unauthorized()
    return decode_access_token(credentials.credentials)


def resolve_request_user_id(
    authenticated_user_id: str, requested_user_id: str | None
) -> str:
    if requested_user_id is not None and requested_user_id != authenticated_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="user_id does not match authenticated user",
        )
    return authenticated_user_id
