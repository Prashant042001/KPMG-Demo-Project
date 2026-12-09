"""Reading of single source values: names, identifiers, coordinates and the free-text equipment columns.

Every function is pure and works from the vocabulary of an import profile. The rule throughout: a value is
recorded only when the source states it. Text that is not in the vocabulary is never guessed; it comes back as a
``Finding`` so the import can put it in front of a person.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from typing import Any

from app.inventory.models import technology_code

REVIEW, NOTICE = "review", "notice"

UNKNOWN = "unknown"  # the cell is blank: nothing is known
ABSENT = "absent"  # the source says there is none
PRESENT = "present"  # the source supports that the equipment exists
UNCLEAR = "unclear"  # the cell has text that cannot be relied on


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str


def is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def text_of(value: Any) -> str:
    """The value as trimmed text; whole numbers without a decimal point."""
    if is_blank(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def name_key(value: Any) -> str:
    """Matching key of a name: case, spaces and punctuation are ignored ('Alpha-Tower' == 'alpha tower')."""
    return "".join(ch for ch in text_of(value).casefold() if ch.isalnum())


def whole_number(value: Any) -> int | None:
    if isinstance(value, bool) or is_blank(value):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    text = str(value).strip()
    return int(text) if text.isdigit() else None


def number(value: Any) -> float | None:
    if isinstance(value, bool) or is_blank(value):
        return None
    try:
        result = float(str(value).strip()) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def technologies(value: Any) -> list[str]:
    """'2G/3G/4G' -> ['2G', '3G', '4G'] (each once, in the order written)."""
    codes = [technology_code(part) for part in re.split(r"[/,;]+", text_of(value))]
    return list(dict.fromkeys(code for code in codes if code))


class Vocabulary:
    """The words of an import profile, looked up by ``name_key`` so spelling case and spacing do not matter."""

    def __init__(self, raw: dict[str, Any]):
        self._raw = raw
        self._sets: dict[str, set[str]] = {}
        self._maps: dict[str, dict[str, str]] = {}

    def has(self, group: str, value: Any) -> bool:
        if group not in self._sets:
            self._sets[group] = {name_key(word) for word in self._raw.get(group, [])}
        return name_key(value) in self._sets[group]

    def lookup(self, group: str, value: Any) -> str | None:
        """Canonical label for ``value`` in a {label: [spellings]} group, or None when it is not listed."""
        if group not in self._maps:
            self._maps[group] = {
                name_key(spelling): label
                for label, spellings in self._raw.get(group, {}).items() for spelling in [label, *spellings]
            }
        return self._maps[group].get(name_key(value))

    def limits(self, group: str) -> tuple[float, float]:
        low, high = self._raw[group]
        return float(low), float(high)


# ------------------------------------------------------------------------------------------------------ coordinates

@dataclass(frozen=True)
class Coordinates:
    source_latitude: float | None
    source_longitude: float | None
    latitude: float | None  # usable values: set only when the validation is unambiguous
    longitude: float | None
    status: str | None  # original | corrected | needs_confirmation
    finding: Finding | None = None


def classify_coordinates(latitude: Any, longitude: Any, country: dict[str, Any]) -> Coordinates:
    """Validate a coordinate pair against the country's extent, trying it as labelled and exchanged.

    Usable coordinates are returned only when exactly one of the two readings lies inside the country. The source
    values are always returned unchanged.
    """
    lat, lon = number(latitude), number(longitude)
    if lat is None or lon is None:
        missing = is_blank(latitude) and is_blank(longitude)
        message = "No coordinates in the source." if missing else "The coordinates are incomplete or not numbers."
        return Coordinates(lat, lon, None, None, None if missing else "needs_confirmation",
                           Finding("coordinates_missing" if missing else "coordinates_invalid", REVIEW, message))
    (lat_low, lat_high), (lon_low, lon_high) = country["latitude"], country["longitude"]
    inside = lambda a, b: lat_low <= a <= lat_high and lon_low <= b <= lon_high  # noqa: E731
    as_labelled, exchanged = inside(lat, lon), inside(lon, lat)
    where = country.get("name", "the country")
    if as_labelled and not exchanged:
        return Coordinates(lat, lon, lat, lon, "original")
    if exchanged and not as_labelled:
        return Coordinates(lat, lon, lon, lat, "corrected", Finding(
            "coordinates_exchanged", NOTICE,
            f"Latitude and longitude are exchanged in the source: the point is inside {where} only the other way "
            "round. The exchanged values are used; the source values are kept."))
    reason = "either way round" if as_labelled else "neither as labelled nor exchanged"
    return Coordinates(lat, lon, None, None, "needs_confirmation", Finding(
        "coordinates_unconfirmed", REVIEW, f"The coordinates are inside {where} {reason}; no coordinates are used."))


# -------------------------------------------------------------------------------------------------------- equipment

@dataclass
class Equipment:
    """What one source cell supports about one kind of equipment."""

    state: str = UNKNOWN
    manufacturer: str | None = None
    model: str | None = None
    specs: dict[str, Any] = field(default_factory=dict)
    faulty: bool = False
    findings: list[Finding] = field(default_factory=list)

    def unclear(self, code: str, message: str) -> Equipment:
        self.state = UNCLEAR
        self.findings.append(Finding(code, REVIEW, message))
        return self


def parse_make(value: Any, vocab: Vocabulary, makes: str, what: str) -> Equipment:
    """A cell that holds only a manufacturer name (the BTS column)."""
    item = Equipment()
    if is_blank(value):
        return item
    if vocab.has("absent", value):
        item.state = ABSENT
        return item
    item.manufacturer = vocab.lookup(makes, value)
    if item.manufacturer is None:
        return item.unclear(f"{what}_value_not_recognised", f"The {what} value is not a known manufacturer.")
    item.state = PRESENT
    return item


def parse_rectifier(value: Any, vocab: Vocabulary) -> Equipment:
    item = Equipment()
    text = text_of(value)
    if not text:
        return item
    if vocab.has("absent", text):
        item.state = ABSENT
        return item
    if vocab.has("rectifier_not_a_make", text):
        return item.unclear("rectifier_value_unclear", "The rectifier value does not name a rectifier.")
    parts = [part for part in text.split("/") if part.strip()]
    if len(parts) > 1 and all(vocab.lookup("rectifier_makes", part) for part in parts):
        item.state = PRESENT
        item.findings.append(Finding("rectifier_multiple_makes", REVIEW,
                                     "Several rectifier manufacturers are named; the manufacturer is left blank."))
        return item
    words = text.split()
    for size in range(len(words), 0, -1):
        make = vocab.lookup("rectifier_makes", " ".join(words[:size]))
        if make is None:
            continue
        item.state, item.manufacturer = PRESENT, make
        rest = " ".join(words[size:])
        if rest and any(ch.isdigit() for ch in rest):
            item.model = rest
        elif rest:
            item.findings.append(Finding("rectifier_text_not_mapped", NOTICE,
                                         "Text after the rectifier manufacturer is not recorded on the asset."))
        return item
    return item.unclear("rectifier_value_not_recognised", "The rectifier value is not a known manufacturer.")


def parse_module_count(value: Any, vocab: Vocabulary) -> tuple[int | None, Finding | None]:
    count = whole_number(value)
    if count is not None or is_blank(value) or vocab.has("absent", value):
        return count, None
    return None, Finding("module_count_not_a_number", NOTICE, "The number of rectifier modules is not a number.")


_LEADING_COUNT = re.compile(r"^(\d+)(?=\s*[*x]|\s+\D)", re.IGNORECASE)


def parse_battery(value: Any, vocab: Vocabulary) -> Equipment:
    """Battery column: a number of banks, a statement that there are none, or text."""
    item = Equipment()
    if is_blank(value):
        return item
    count = whole_number(value)
    text = text_of(value)
    if count is None:
        if vocab.has("absent", text):
            item.state = ABSENT
            return item
        if vocab.has("battery_unclear", text):
            return item.unclear("battery_value_unclear",
                                "The battery value names an enclosure, not batteries or a number of banks.")
        chemistry = next((label for word in re.findall(r"[a-z]+", text.casefold())
                          if (label := vocab.lookup("battery_chemistry", word))), None)
        leading = _LEADING_COUNT.match(text)
        if chemistry is None and not (leading and "batter" in text.casefold()):
            return item.unclear("battery_value_not_recognised", "The battery value could not be read.")
        if chemistry:
            item.specs["chemistry"] = chemistry
        count = int(leading.group(1)) if leading else None
    if count == 0:
        item.state = ABSENT
        return item
    item.state = PRESENT
    if count:
        item.specs["bank_count"] = count
    return item


_QUANTITY = re.compile(r"^\s*(\d+)\s*[*x]+\s*", re.IGNORECASE)
_BTU = re.compile(r"(\d+)\s*btu", re.IGNORECASE)


def parse_aircon(value: Any, vocab: Vocabulary) -> tuple[str, list[Equipment], list[Finding]]:
    """Air-conditioning column -> (state, one entry per unit to record, findings).

    One entry per unit only when a quantity is written ('2*YORK 18000BTU'). Without a written quantity there is a
    single entry, and its manufacturer is left blank when several are named.
    """
    text = text_of(value)
    if not text:
        return UNKNOWN, [], []
    if vocab.has("absent", text):
        return ABSENT, [], []
    if vocab.has("aircon_not_equipment", text):
        return UNCLEAR, [], [Finding("aircon_value_not_equipment", NOTICE,
                                     "The air-conditioning value does not describe an air conditioner.")]
    findings: list[Finding] = []
    specs: dict[str, Any] = {}
    quantity = None
    if match := _QUANTITY.match(text):
        quantity, text = int(match.group(1)), text[match.end():]
    ratings = sorted({int(r) for r in _BTU.findall(text)})
    low, high = vocab.limits("aircon_capacity_btu_h")
    if len(ratings) == 1 and low <= ratings[0] <= high:
        specs["cooling_capacity_btu_h"] = ratings[0]
    elif ratings:
        findings.append(Finding("aircon_capacity_not_recorded", REVIEW,
                                "The cooling capacity is implausible or stated more than once; it is left blank."))
    rest = _BTU.sub(" ", text)
    makes: list[str] = []
    unread: list[str] = []
    whole_type = vocab.lookup("aircon_unit_types", rest)
    if whole_type:
        specs["unit_type"] = whole_type
    else:
        for word in re.split(r"[,/&\s]+", rest):
            if not name_key(word) or name_key(word) == "and":
                continue
            if make := vocab.lookup("aircon_makes", word):
                makes.append(make)
            elif kind := vocab.lookup("aircon_unit_types", word):
                specs["unit_type"] = kind
            else:
                unread.append(word)
    makes = list(dict.fromkeys(makes))
    if not makes and not specs or (quantity is not None and not 1 <= quantity <= 10):
        return UNCLEAR, [], [Finding("aircon_value_not_recognised", REVIEW, "The air-conditioning value could not be read.")]
    if unread:
        findings.append(Finding("aircon_text_not_mapped", REVIEW,
                                "Part of the air-conditioning value could not be read and is not recorded."))
    if quantity is None:
        unit_makes = [makes[0] if len(makes) == 1 else None]
    elif len(makes) <= 1:
        unit_makes = [makes[0] if makes else None] * quantity
    elif len(makes) == quantity:
        unit_makes = makes
    else:
        unit_makes = [None] * quantity
    if len(makes) > 1 and unit_makes[0] is None:
        findings.append(Finding("aircon_multiple_makes", REVIEW,
                                "Several air-conditioner manufacturers are named without a matching quantity; "
                                "the manufacturer is left blank."))
    return PRESENT, [Equipment(PRESENT, manufacturer=make, specs=dict(specs)) for make in unit_makes], findings


_KVA = re.compile(r"(\d+(?:\.\d+)?)\s*kva", re.IGNORECASE)


def parse_genset(value: Any, vocab: Vocabulary) -> Equipment:
    item = Equipment()
    text = text_of(value)
    if not text:
        return item
    if vocab.has("absent", text):
        item.state = ABSENT
        return item
    if vocab.has("generator_faulty", text):
        item.state, item.faulty = PRESENT, True
        return item
    if vocab.has("present", text):
        item.state = PRESENT
        return item
    rating = _KVA.search(text)
    rest = _KVA.sub(" ", text).strip()
    make = vocab.lookup("generator_makes", rest) if rest else None
    if not rating and not make:
        return item.unclear("generator_value_not_recognised", "The generator value could not be read.")
    item.state, item.manufacturer = PRESENT, make
    if rating:
        item.specs["rated_capacity_kva"] = float(rating.group(1))
    if rest and not make:
        item.findings.append(Finding("generator_text_not_mapped", REVIEW,
                                     "Part of the generator value could not be read and is not recorded."))
    return item


def parse_presence(value: Any, vocab: Vocabulary, what: str) -> Equipment:
    """A column that only says whether something exists (the solar column)."""
    item = Equipment()
    if is_blank(value):
        return item
    if vocab.has("absent", value):
        item.state = ABSENT
    elif vocab.has("present", value):
        item.state = PRESENT
    else:
        item.unclear(f"{what}_value_not_recognised", f"The {what} value could not be read.")
    return item


@dataclass(frozen=True)
class InstallationDate:
    installed_on: dt.date | None = None  # only when day, month and year are certain
    year: int | None = None
    finding: Finding | None = None


_DAY_FIRST = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")
_AMBIGUOUS = Finding("installation_date_ambiguous", NOTICE,
                     "Day and month of the installation date cannot be told apart; only the year is recorded.")


def parse_installation_date(value: Any) -> InstallationDate:
    """A year, a day-month-year text or a spreadsheet date. Day and month are trusted only when unmistakable."""
    if is_blank(value):
        return InstallationDate()
    if isinstance(value, (dt.datetime, dt.date)):
        date = value.date() if isinstance(value, dt.datetime) else value
        if date.day > 12 or date.day == date.month:
            return InstallationDate(date, date.year)
        return InstallationDate(None, date.year, _AMBIGUOUS)
    year = whole_number(value)
    if year is not None:
        if 1950 <= year <= 2100:
            return InstallationDate(None, year)
    elif match := _DAY_FIRST.match(str(value).strip()):
        day, month, year = (int(part) for part in match.groups())
        if day > 12 >= month or day == month <= 12:
            return InstallationDate(dt.date(year, month, day), year)
        if day <= 12 and month <= 12:
            return InstallationDate(None, year, _AMBIGUOUS)
    return InstallationDate(None, None, Finding("installation_date_not_recognised", REVIEW,
                                                "The installation date could not be read."))


def parse_meter_number(value: Any, vocab: Vocabulary) -> tuple[str | None, Finding | None]:
    text = text_of(value)
    if not text or vocab.has("absent", text):
        return None, None
    if any(ch.isdigit() for ch in text):
        return text, None
    return None, Finding("meter_value_not_a_number", NOTICE, "The meter number cell holds a remark, not a number.")
