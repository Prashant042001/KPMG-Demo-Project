"""Who is acting, what they may do, and the audit trail of what they did.

The acting user is named by the ``X-KNOT-User`` request header (a user id chosen from a list in the application).
This identifies a person for the demonstration; it is NOT authentication: anybody can choose any user. The rest of
the application only depends on ``current_user`` and ``require``, so a real sign-in can replace the header later
without touching the endpoints.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db import get_db
from app.maintenance.models import AppUser, AuditEvent, ROLES


class NotIdentifiedError(AppError):
    status_code = 401
    code = "user_required"


class NotPermittedError(AppError):
    status_code = 403
    code = "not_permitted"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "not_allowed_in_this_state"


class InvalidError(AppError):
    status_code = 422
    code = "invalid_request"


def current_user(db: Session = Depends(get_db), x_knot_user: Annotated[str | None, Header(max_length=12)] = None) -> AppUser | None:
    if not x_knot_user or not x_knot_user.isdigit():
        return None
    user = db.get(AppUser, int(x_knot_user))
    return user if user is not None and user.is_active else None


def require(*roles: str):
    """Dependency: the acting user, who must hold one of ``roles`` (an administrator may do everything)."""
    assert set(roles) <= set(ROLES)

    def dependency(user: AppUser | None = Depends(current_user)) -> AppUser:
        if user is None:
            raise NotIdentifiedError("Choose a user before making changes.")
        if user.role != "administrator" and user.role not in roles:
            raise NotPermittedError(f"This action needs the role: {' or '.join(roles) or 'administrator'}.")
        return user

    return dependency


def user_ref(user: AppUser) -> dict[str, Any]:
    return {"id": user.id, "name": user.name, "role": user.role, "technician_id": user.technician_id,
            "manager_id": user.manager_id, "is_demonstration": user.is_synthetic}


def audit(db: Session, user: AppUser | None, entity_type: str, entity_id: int, action: str, *,
          before: object = None, after: object = None, comment: str | None = None, details: dict | None = None) -> None:
    """Record a change. Added to the session: it is saved, or rolled back, with the change itself."""
    text = lambda value: None if value is None else str(value)[:200]  # noqa: E731
    db.add(AuditEvent(
        entity_type=entity_type, entity_id=entity_id, action=action, from_value=text(before), to_value=text(after),
        user_id=user.id if user else None, user_name=user.name if user else None, user_role=user.role if user else None,
        comment=(comment or None), details=details or None))


def audit_rows(db: Session, entity_type: str, entity_id: int, limit: int = 100) -> list[dict[str, Any]]:
    events = db.query(AuditEvent).filter_by(entity_type=entity_type, entity_id=entity_id).order_by(AuditEvent.id.desc()).limit(limit)
    return [audit_row(e) for e in events]


def audit_row(e: AuditEvent) -> dict[str, Any]:
    return {"id": e.id, "entity_type": e.entity_type, "entity_id": e.entity_id, "action": e.action,
            "from": e.from_value, "to": e.to_value, "user": e.user_name, "role": e.user_role, "comment": e.comment,
            "details": e.details or {}, "at": e.created_at.isoformat() if e.created_at else None}
