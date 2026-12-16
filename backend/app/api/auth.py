from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, decode_access_token, verify_password
from backend.app.db.session import get_db
from backend.app.models.models import Department, User

router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    mobile: str = Field(..., min_length=6, max_length=20)
    password: str = Field(..., min_length=4, max_length=128)


class UserSummary(BaseModel):
    id: int
    name: str
    mobile: str
    role: str
    department_id: str | None = None
    department_name: str | None = None


def _resolve_department_name(db: Session, department_id: str | None) -> str | None:
    if not department_id:
        return None
    dept = db.get(Department, department_id)
    return dept.department_name if dept is not None else None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.execute(select(User).where(User.mobile == body.mobile.strip())).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile number or password",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    token = create_access_token(
        subject=str(user.id),
        role=user.role,
        extra={"name": user.name, "department_id": user.department_id},
    )
    return TokenResponse(
        access_token=token,
        user=UserSummary(
            id=user.id,
            name=user.name,
            mobile=user.mobile,
            role=user.role,
            department_id=user.department_id,
            department_name=_resolve_department_name(db, user.department_id),
        ),
    )


@router.get("/me", response_model=UserSummary)
def me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserSummary:
    return UserSummary(
        id=current_user.id,
        name=current_user.name,
        mobile=current_user.mobile,
        role=current_user.role,
        department_id=current_user.department_id,
        department_name=_resolve_department_name(db, current_user.department_id),
    )
