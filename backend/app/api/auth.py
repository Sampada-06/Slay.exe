import re
import secrets

from cryptography.x509 import load_pem_x509_certificate
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import httpx
import jwt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from backend.app.db.session import get_db
from backend.app.models.models import Department, User

router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)
_MOBILE_RE = re.compile(r"^\+?\d{10,15}$")


class LoginRequest(BaseModel):
    mobile: str = Field(..., min_length=6, max_length=20)
    password: str = Field(..., min_length=4, max_length=128)
    email: str | None = Field(default=None, max_length=180)


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    mobile: str = Field(..., min_length=10, max_length=20)
    password: str = Field(..., min_length=6, max_length=128)
    email: str | None = Field(default=None, max_length=180)


class UserSummary(BaseModel):
    id: int
    name: str
    mobile: str
    email: str | None = None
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


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Public self-registration endpoint.

    ALWAYS assigns role='citizen' and department_id=None so nobody can self-register
    as an officer or admin. Officer/admin accounts are provisioned separately by admins.
    """
    clean_name = body.name.strip()
    clean_mobile = re.sub(r"[\s-]", "", body.mobile.strip())
    if len(clean_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter your full name.",
        )
    if not _MOBILE_RE.match(clean_mobile):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid 10-to-15 digit mobile number.",
        )

    existing = db.execute(select(User).where(User.mobile == clean_mobile)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this mobile number already exists. Please sign in instead.",
        )

    clean_email = (body.email or "").strip() or None
    user = User(
        name=clean_name,
        mobile=clean_mobile,
        email=clean_email,
        password_hash=hash_password(body.password),
        role="citizen",
        department_id=None,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        subject=str(user.id),
        role=user.role,
        extra={"name": user.name, "department_id": None},
    )
    return TokenResponse(
        access_token=token,
        user=UserSummary(
            id=user.id,
            name=user.name,
            mobile=user.mobile,
            email=user.email,
            role=user.role,
            department_id=None,
            department_name=None,
        ),
    )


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

    clean_email = (body.email or "").strip()
    if clean_email and "@" in clean_email and user.email != clean_email:
        user.email = clean_email
        db.commit()
        db.refresh(user)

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
            email=user.email,
            role=user.role,
            department_id=user.department_id,
            department_name=_resolve_department_name(db, user.department_id),
        ),
    )


class FirebaseLoginRequest(BaseModel):
    id_token: str = Field(..., min_length=20)
    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=180)


_GOOGLE_CERTS_URL = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"


def _verify_firebase_id_token(id_token: str, project_id: str) -> dict:
    """Verify a Firebase ID token against Google's public x509 certificates (no secret key needed)."""
    header = jwt.get_unverified_header(id_token)
    kid = header.get("kid")
    if not kid:
        raise ValueError("Missing token key id (kid)")
    resp = httpx.get(_GOOGLE_CERTS_URL, timeout=10.0)
    resp.raise_for_status()
    certs = resp.json()
    cert_pem = certs.get(kid)
    if not cert_pem:
        raise ValueError("Unknown signing key")
    public_key = load_pem_x509_certificate(cert_pem.encode("utf-8")).public_key()
    return jwt.decode(
        id_token,
        public_key,
        algorithms=["RS256"],
        audience=project_id,
        issuer=f"https://securetoken.google.com/{project_id}",
    )


@router.post("/firebase-login", response_model=TokenResponse)
def firebase_login(body: FirebaseLoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Real SMS OTP login via Firebase Phone Auth. Verifies ID token server-side and issues app JWT."""
    project_id = get_settings().firebase_project_id.strip()
    if not project_id:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Firebase Auth not configured.")
    try:
        claims = _verify_firebase_id_token(body.id_token, project_id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired OTP token: {exc}",
        ) from exc

    phone = str(claims.get("phone_number") or "").strip()
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verified phone number missing from Firebase token.",
        )
    local_mobile = digits[-10:]

    user = (
        db.execute(
            select(User).where((User.mobile == local_mobile) | (User.mobile == phone))
        )
        .scalars()
        .first()
    )
    if user is None:
        clean_name = (body.name or "").strip() or f"Citizen {local_mobile[-4:]}"
        clean_email = (body.email or "").strip() or None
        user = User(
            name=clean_name,
            mobile=local_mobile,
            email=clean_email,
            password_hash=hash_password(secrets.token_urlsafe(16)),
            role="citizen",
            department_id=None,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    elif not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
    else:
        clean_email = (body.email or "").strip()
        if clean_email and "@" in clean_email and user.email != clean_email:
            user.email = clean_email
            db.commit()
            db.refresh(user)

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
            email=user.email,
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
        email=current_user.email,
        role=current_user.role,
        department_id=current_user.department_id,
        department_name=_resolve_department_name(db, current_user.department_id),
    )
