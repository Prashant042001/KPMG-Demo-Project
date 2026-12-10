"""Maintenance figures, with demonstration records kept apart from actual ones.

``actual`` is computed from records that are not synthetic, always. Synthetic records are never added into it:
when they are asked for they are returned beside it, under ``synthetic``, as plain counts by status. A completion
percentage, an open-defect count or an approval rate therefore cannot be inflated by demonstration data.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.inventory.models import Site
from app.maintenance import models as m

# Statuses of actual records. Demonstration statuses (COMPLETED_DEMO, OPEN_DEMO ...) are deliberately not listed.
WORK_ORDER_DONE = {"completed", "closed"}
WORK_ORDER_VOID = {"cancelled"}
DEFECT_CLOSED = {"closed", "resolved", "cancelled"}
APPROVED, REJECTED = {"approved"}, {"rejected"}


def actual(model: type):
    """Filter for the operational records of a maintenance table."""
    return model.is_synthetic.is_(False)


def _by(session: Session, model: type, column, synthetic: bool, operator_id: int | None) -> dict[str, int]:
    stmt = select(column, func.count()).where(model.is_synthetic.is_(synthetic)).group_by(column)
    if operator_id is not None and hasattr(model, "site_id"):
        stmt = stmt.join(Site, Site.id == model.site_id).where(Site.operator_id == operator_id)
    return {str(k): n for k, n in session.execute(stmt)}


def _pick(counts: dict[str, int], statuses: set[str]) -> int:
    return sum(n for status, n in counts.items() if status.lower() in statuses)


def _percent(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None  # None: nothing to measure, not 0 %


TABLES = {
    "schedules": (m.MaintenanceSchedule, m.MaintenanceSchedule.status),
    "work_orders": (m.WorkOrder, m.WorkOrder.status),
    "inspection_runs": (m.InspectionRun, m.InspectionRun.status),
    "defects": (m.Defect, m.Defect.status),
    "corrective_actions": (m.CorrectiveAction, m.CorrectiveAction.status),
    "approvals": (m.ManagerApproval, m.ManagerApproval.decision),
    "reports": (m.MaintenanceReport, m.MaintenanceReport.status),
    "manual_entries": (m.ManualMaintenanceEntry, m.ManualMaintenanceEntry.status),
}


def maintenance_kpis(session: Session, *, operator_id: int | None = None, include_synthetic: bool = False) -> dict[str, Any]:
    """Operational maintenance figures. Demonstration records are reported separately, and only when asked for."""
    counts = {name: _by(session, model, column, False, operator_id) for name, (model, column) in TABLES.items()}
    orders, defects, approvals = counts["work_orders"], counts["defects"], counts["approvals"]
    planned = sum(orders.values()) - _pick(orders, WORK_ORDER_VOID)
    done = _pick(orders, WORK_ORDER_DONE)
    decided = _pick(approvals, APPROVED) + _pick(approvals, REJECTED)
    result: dict[str, Any] = {
        "actual": {
            "work_orders": {"total": sum(orders.values()), "completed": done, "completion_percent": _percent(done, planned)},
            "defects": {"total": sum(defects.values()), "open": sum(defects.values()) - _pick(defects, DEFECT_CLOSED)},
            "approvals": {"total": sum(approvals.values()), "approved": _pick(approvals, APPROVED),
                          "rejected": _pick(approvals, REJECTED), "pending": sum(approvals.values()) - decided,
                          "approval_percent": _percent(_pick(approvals, APPROVED), decided)},
            "by_status": counts,
        },
        "synthetic_included": include_synthetic,
    }
    if include_synthetic:
        result["synthetic"] = {
            "label": "Synthetic demonstration records. Not actual maintenance, defects, evidence or approvals.",
            "by_status": {name: _by(session, model, column, True, operator_id) for name, (model, column) in TABLES.items()},
        }
    return result
