"""Authentication and role-based access (FR-B-02, SEC-02, SEC-09).

`AUTH_MODE=firebase` verifies Firebase ID tokens on every request. `AUTH_MODE=dev` accepts
`Bearer dev:<auth_uid>` for local work against seeded users; it is refused outside sqlite DBs
as a guard against shipping it.
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import AuditLog, Patient, PatientIdentity, User


@dataclass(frozen=True)
class CurrentUser:
    id: str
    role: str
    display_name: str | None
    patient_id: str | None  # set for role=patient


_firebase_app = None


def _verify_firebase(token: str, settings: Settings) -> str:
    global _firebase_app
    import firebase_admin
    from firebase_admin import auth as fb_auth

    if _firebase_app is None:
        project = settings.firebase_project_id
        _firebase_app = firebase_admin.initialize_app(
            options={"projectId": project} if project else None
        )
    try:
        decoded = fb_auth.verify_id_token(token, app=_firebase_app)
    except Exception as exc:  # firebase raises several unrelated error types
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from exc
    if not decoded.get("email_verified", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Email not verified")
    return decoded["uid"]


def _resolve_uid(token: str, settings: Settings) -> str:
    if settings.auth_mode == "dev":
        if not settings.database_url.startswith("sqlite"):
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Dev auth on non-dev DB")
        if not token.startswith("dev:"):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Expected dev:<uid> token")
        return token.removeprefix("dev:")
    return _verify_firebase(token, settings)


# Declared as a security scheme so /docs shows an "Authorize" button.
_bearer = HTTPBearer(auto_error=False, description="Firebase ID token, or dev:<uid> in dev mode")


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    uid = _resolve_uid(creds.credentials.strip(), settings)

    # Role comes from our DB (set server-side), never from the client.
    user = db.scalar(select(User).where(User.auth_uid == uid))
    if user is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No FormFlex account")
    patient_id = None
    if user.role == "patient":
        patient_id = db.scalar(
            select(PatientIdentity.patient_id).where(PatientIdentity.user_id == user.id)
        )
    return CurrentUser(user.id, user.role, user.display_name, patient_id)


def require_role(*roles: str):
    def dep(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for this role")
        return user

    return dep


def authorize_patient(db: Session, user: CurrentUser, patient_id: str) -> Patient:
    """Object-level authorization. Unknown and forbidden both return 404 to avoid leaking
    which patient IDs exist."""
    patient = db.get(Patient, patient_id)
    allowed = patient is not None and (
        user.role == "admin"
        or (user.role == "patient" and user.patient_id == patient_id)
        or (user.role == "pt" and patient.pt_id == user.id)
    )
    if not allowed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    if user.role in ("pt", "admin"):
        db.add(AuditLog(actor_id=user.id, patient_id=patient_id, action="view_patient"))
        db.commit()
    return patient
