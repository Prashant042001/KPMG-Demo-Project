"""Workflow states of maintenance records, and the maintenance frequencies.

A record's ``status`` column holds the text its source wrote (``OPEN_DEMO``, ``COMPLETED_PENDING_APPROVAL`` ...) until
somebody acts on the record in the application, which writes one of the states below. ``state`` reads either
spelling as a state; ``stored`` lists every stored spelling of a state, for filtering.
"""
from __future__ import annotations

import datetime as dt

SCHEDULE = {
    "planned": ("planned", "PLANNED_DEMO"),
    "work_order_raised": ("work_order_raised",),
    "completed": ("completed", "COMPLETED_DEMO"),
    "cancelled": ("cancelled",),
}
WORK_ORDER = {
    "open": ("open",),
    "assigned": ("assigned",),
    "in_progress": ("in_progress",),
    "pending_approval": ("pending_approval", "COMPLETED_PENDING_APPROVAL"),
    "rework": ("rework",),
    "approved": ("approved",),
    "rejected": ("rejected",),
    "cancelled": ("cancelled",),
}
INSPECTION = {
    "in_progress": ("in_progress",),
    "submitted": ("submitted", "SUBMITTED_FOR_REVIEW"),
    "rework": ("rework",),
    "approved": ("approved",),
    "rejected": ("rejected",),
}
DEFECT = {
    "open": ("open", "OPEN_DEMO"),
    "in_progress": ("in_progress",),
    "resolved": ("resolved",),
    "closed": ("closed",),
}
ACTION = {
    "pending": ("pending", "PENDING_DEMO"),
    "in_progress": ("in_progress",),
    "completed": ("completed",),
    "verified": ("verified",),
}
APPROVAL = {
    "pending": ("pending", "PENDING"),
    "approved": ("approved",),
    "rejected": ("rejected",),
    "returned": ("returned",),
}
REPORT = {
    "draft": ("draft", "DRAFT_PENDING_APPROVAL"),
    "final": ("final",),
    "rejected": ("rejected",),
}
POLICY = {
    "draft": ("draft", "DRAFT_REQUIRES_OPERATOR_APPROVAL"),
    "approved": ("approved",),
    "retired": ("retired",),
}

# Work that is still to be done, per kind of record.
WORK_ORDER_OPEN = ("open", "assigned", "in_progress", "rework", "pending_approval")
DEFECT_OPEN = ("open", "in_progress")
ACTION_OPEN = ("pending", "in_progress")

PRIORITIES = ("P1", "P2", "P3", "P4")
SEVERITIES = ("Critical", "High", "Medium", "Low")
RESULTS = ("PASS", "FAIL", "NA")
RESPONSE_TYPES = ("pass_fail", "measurement", "text")

# Frequency code -> days between two occurrences.
FREQUENCIES = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 91, "half_yearly": 182, "annual": 365}


def state(vocabulary: dict[str, tuple[str, ...]], status: str | None) -> str:
    """The state a stored status stands for; an unknown spelling is returned in lower case, never guessed."""
    for name, spellings in vocabulary.items():
        if status in spellings:
            return name
    return (status or "unknown").lower()


def stored(vocabulary: dict[str, tuple[str, ...]], *states: str) -> list[str]:
    return [spelling for name in states for spelling in vocabulary.get(name, (name,))]


def frequency_code(text: str | None) -> str | None:
    """The frequency a free-text interval starts with ("Monthly visual" -> monthly); None when it names none."""
    words = (text or "").strip().lower().replace("-", " ")
    prefixes = (("half year", "half_yearly"), ("half_year", "half_yearly"), ("dai", "daily"), ("week", "weekly"),
                ("month", "monthly"), ("quarter", "quarterly"), ("annual", "annual"), ("year", "annual"))
    return next((code for prefix, code in prefixes if words.startswith(prefix)), None)


def next_due(day: dt.date, frequency: str | None) -> dt.date | None:
    days = FREQUENCIES.get(frequency or "")
    return day + dt.timedelta(days=days) if days else None


def timing(due: dt.date | None, state_name: str, reference: dt.date) -> str | None:
    """Where a planned schedule stands against the reference date; None once it is no longer waiting."""
    if due is None or state_name not in ("planned", "work_order_raised"):
        return None
    if due < reference:
        return "overdue"
    return "due_today" if due == reference else "upcoming"
