"""Validation of an asset's technical specifications against its equipment type's attribute definitions.

Specifications are stored as a JSON object keyed by attribute key, each value in the unit the definition names.
A missing key means the value is not known: it never means the equipment lacks that property.
"""
from __future__ import annotations

import datetime as dt
import enum
import math
from typing import Any, Iterable, Protocol


class AttributeType(str, enum.Enum):
    TEXT = "text"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"  # stored as an ISO 8601 string (YYYY-MM-DD)
    CHOICE = "choice"  # one of the definition's ``choices``


NUMERIC_TYPES = (AttributeType.INTEGER, AttributeType.NUMBER)
_TRUE, _FALSE = {"true", "yes", "y", "1"}, {"false", "no", "n", "0"}


class AttributeDefinition(Protocol):
    key: str
    label: str
    data_type: AttributeType
    unit: str | None
    is_required: bool
    min_value: float | None
    max_value: float | None
    choices: list[str] | None


class SpecValidationError(ValueError):
    """One or more specification values do not satisfy the equipment type's attribute definitions."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("must be a number")
    try:
        number = float(value.strip()) if isinstance(value, str) else float(value)
    except ValueError:
        raise ValueError("must be a number") from None
    if not math.isfinite(number):
        raise ValueError("must be a number")
    return number


def _coerce(definition: AttributeDefinition, value: Any) -> Any:
    kind = AttributeType(definition.data_type)
    if kind is AttributeType.TEXT:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("must be text")
        return str(value).strip()
    if kind is AttributeType.NUMBER:
        return _number(value)
    if kind is AttributeType.INTEGER:
        number = _number(value)
        if not number.is_integer():
            raise ValueError("must be a whole number")
        return int(number)
    if kind is AttributeType.BOOLEAN:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower() if isinstance(value, str) else ""
        if text in _TRUE or text in _FALSE:
            return text in _TRUE
        raise ValueError("must be true or false")
    if kind is AttributeType.DATE:
        if isinstance(value, dt.datetime):
            return value.date().isoformat()
        if isinstance(value, dt.date):
            return value.isoformat()
        try:
            return dt.date.fromisoformat(value.strip()).isoformat()
        except (AttributeError, ValueError):
            raise ValueError("must be a date in YYYY-MM-DD form") from None
    choices = {str(c).casefold(): c for c in definition.choices or []}
    match = choices.get(str(value).strip().casefold()) if isinstance(value, str) else None
    if match is None:
        raise ValueError("must be one of: " + ", ".join(choices.values()))
    return match


def validate_specs(
    definitions: Iterable[AttributeDefinition], specs: dict[str, Any] | None, *, require_complete: bool = False
) -> dict[str, Any]:
    """Return ``specs`` with every value checked and converted to its defined type.

    * A key the equipment type does not define is rejected, so a typing error cannot create a stray attribute.
    * Blank values (``None`` or empty text) are dropped: the value is unknown.
    * Numbers must lie within the definition's ``min_value`` / ``max_value``.
    * ``is_required`` attributes are enforced only with ``require_complete=True``. Source data is often incomplete,
      so by default a missing required value is a completeness gap (see ``missing_required``), not an error.
    """
    if specs is not None and not isinstance(specs, dict):
        raise SpecValidationError(["Specifications must be an object of attribute keys and values."])
    by_key = {d.key: d for d in definitions}
    clean: dict[str, Any] = {}
    errors: list[str] = []
    for key, value in (specs or {}).items():
        definition = by_key.get(key)
        if definition is None:
            errors.append(f"'{key}' is not an attribute of this equipment type")
            continue
        if is_blank(value):
            continue
        unit = f" {definition.unit}" if definition.unit else ""
        try:
            converted = _coerce(definition, value)
            if AttributeType(definition.data_type) in NUMERIC_TYPES:
                if definition.min_value is not None and converted < definition.min_value:
                    raise ValueError(f"must be at least {definition.min_value:g}{unit}")
                if definition.max_value is not None and converted > definition.max_value:
                    raise ValueError(f"must be at most {definition.max_value:g}{unit}")
        except ValueError as exc:
            errors.append(f"{definition.label} ({key}) {exc}")
            continue
        clean[key] = converted
    if require_complete:
        errors += [f"{d.label} ({d.key}) is required" for d in by_key.values() if d.is_required and d.key not in clean]
    if errors:
        raise SpecValidationError(errors)
    return clean


def missing_required(definitions: Iterable[AttributeDefinition], specs: dict[str, Any] | None) -> list[str]:
    """Keys of required attributes with no known value: a completeness gap to report, never an inferred fact."""
    return [d.key for d in definitions if d.is_required and is_blank((specs or {}).get(d.key))]
