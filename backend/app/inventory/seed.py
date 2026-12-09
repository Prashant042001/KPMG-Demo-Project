"""Load the inventory reference data (equipment types and their attribute definitions) into the database.

    python -m app.inventory.seed        (from the backend folder, after ``python -m alembic upgrade head``)

Safe to repeat: equipment types are matched by code and attributes by key, then created or updated to match the
file. Nothing is deleted, so entries added through the application are kept.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR
from app.db import session_scope
from app.inventory.models import EquipmentType, EquipmentTypeAttribute, InfrastructureCategory
from app.inventory.specs import NUMERIC_TYPES, AttributeType

REFERENCE_FILE = BACKEND_DIR / "config" / "seed" / "inventory_reference.json"
_ATTRIBUTE_FIELDS = ("unit", "min_value", "max_value", "choices", "description")


def load_reference(path: Path = REFERENCE_FILE) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _check_attribute(type_code: str, spec: dict[str, Any]) -> AttributeType:
    where = f"{type_code}.{spec.get('key')}"
    kind = AttributeType(spec["data_type"])
    if kind is AttributeType.CHOICE and not spec.get("choices"):
        raise ValueError(f"{where}: a choice attribute needs 'choices'.")
    if kind is not AttributeType.CHOICE and spec.get("choices"):
        raise ValueError(f"{where}: only a choice attribute may have 'choices'.")
    if kind not in NUMERIC_TYPES and (spec.get("min_value") is not None or spec.get("max_value") is not None):
        raise ValueError(f"{where}: only a numeric attribute may have min_value / max_value.")
    return kind


def seed_reference_data(session: Session, data: dict[str, Any] | None = None) -> dict[str, int]:
    """Create or update equipment types and attribute definitions from ``data`` (default: the reference file)."""
    data = load_reference() if data is None else data
    categories = {c.code: c for c in session.scalars(select(InfrastructureCategory))}
    existing = {t.code: t for t in session.scalars(select(EquipmentType))}
    counts = {"equipment_types_created": 0, "attributes_created": 0}

    for order, entry in enumerate(data.get("equipment_types", []), start=1):
        code = entry["code"]
        category = categories.get(entry["category"])
        if category is None:
            raise ValueError(f"{code}: unknown infrastructure category '{entry['category']}'.")
        kind = existing.get(code)
        if kind is None:
            kind = EquipmentType(code=code)
            session.add(kind)
            counts["equipment_types_created"] += 1
        kind.name, kind.category, kind.description, kind.sort_order = entry["name"], category, entry.get("description"), order

        attributes = {a.key: a for a in kind.attributes}
        for position, spec in enumerate(entry.get("attributes", []), start=1):
            data_type = _check_attribute(code, spec)
            attribute = attributes.get(spec["key"])
            if attribute is None:
                attribute = EquipmentTypeAttribute(key=spec["key"])
                kind.attributes.append(attribute)
                counts["attributes_created"] += 1
            attribute.label, attribute.data_type, attribute.sort_order = spec["label"], data_type, position
            attribute.is_required = bool(spec.get("is_required", False))
            for field in _ATTRIBUTE_FIELDS:
                setattr(attribute, field, spec.get(field))
    session.flush()
    return counts


def main() -> None:
    with session_scope() as session:
        counts = seed_reference_data(session)
    print("Inventory reference data loaded: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
