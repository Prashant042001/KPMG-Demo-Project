"""Read-only access to the source workbooks.

A workbook is read once into memory; the checksum and the parsed worksheets come from those same bytes. Nothing
here opens a source file for writing.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import BACKEND_DIR
from app.inventory.importer.parsing import is_blank, name_key, text_of

PROFILE_DIR = BACKEND_DIR / "config" / "import"
# The generic example. An operator's own profile is passed with --profile and is not kept in Git.
DEFAULT_PROFILE = PROFILE_DIR / "example_inventory.json"


class InventoryImportError(Exception):
    """The import cannot run or continue. The message never contains source records."""


def load_profile(path: Path | str | None = None) -> dict[str, Any]:
    with Path(path or DEFAULT_PROFILE).open(encoding="utf-8") as fh:
        return json.load(fh)


def profile_files(profile: dict[str, Any]) -> list[str]:
    tables = [profile["site_list"], *profile.get("site_references", []), *profile.get("equipment_sheets", [])]
    if profile.get("generator_sheet"):
        tables.append(profile["generator_sheet"])
    return list(dict.fromkeys(table["file"] for table in tables))


@dataclass
class SourceFile:
    name: str
    sha256: str
    size: int
    _data: bytes = field(repr=False)
    _sheets: dict[str, pd.DataFrame] = field(default_factory=dict, repr=False)

    def sheet(self, sheet: str) -> pd.DataFrame:
        if sheet not in self._sheets:
            try:
                self._sheets[sheet] = pd.read_excel(io.BytesIO(self._data), sheet_name=sheet, header=None,
                                                    dtype=object, engine="openpyxl")
            except ValueError:
                raise InventoryImportError(f"Worksheet '{sheet}' was not found in '{self.name}'.") from None
        return self._sheets[sheet]


def open_source(folder: Path | str, name: str) -> SourceFile:
    path = Path(folder) / name
    if Path(name).name != name or not path.is_file():
        raise InventoryImportError(f"Source workbook '{name}' was not found in the source folder.")
    data = path.read_bytes()
    return SourceFile(name=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data), _data=data)


def fingerprint(profile: dict[str, Any], sources: list[SourceFile]) -> str:
    """One checksum for the profile and every source file: equal fingerprints mean an identical import."""
    digest = hashlib.sha256(json.dumps(profile, sort_keys=True).encode("utf-8"))
    for source in sorted(sources, key=lambda s: s.name):
        digest.update(f"|{source.name}|{source.sha256}".encode("utf-8"))
    return digest.hexdigest()


@dataclass
class SourceRow:
    file: str
    sheet: str
    row: int  # worksheet row number, as shown in the spreadsheet
    values: dict[str, Any]  # profile field -> cell value (None when blank)
    cells: dict[str, Any]  # header text -> cell value as written, for the audit trail
    labels: dict[str, str] = field(default_factory=dict, repr=False)  # profile field -> header text
    section: str | None = None

    def text(self, field_name: str) -> str:
        return text_of(self.values.get(field_name))

    def get(self, field_name: str) -> Any:
        return self.values.get(field_name)

    @property
    def where(self) -> str:
        return f"{self.sheet} row {self.row}"

    def pick(self, *fields: str) -> dict[str, Any]:
        """The cells of the given fields as written, keyed by their header text."""
        return {self.labels[f]: jsonable(self.values[f]) for f in fields if self.values.get(f) is not None}


def _cell(value: Any) -> Any:
    if is_blank(value) or value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return value.item() if hasattr(value, "item") else value


def jsonable(value: Any) -> Any:
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def read_table(source: SourceFile, table: dict[str, Any]) -> list[SourceRow]:
    """The data rows of a worksheet as described by a profile table: header row, columns and optional sections.

    Blank rows and repeated header rows are skipped. A repeated header row or a row matching ``section_pattern``
    names the section the following rows belong to.
    """
    frame = source.sheet(table["sheet"])
    header_index = int(table["header_row"]) - 1
    if header_index >= len(frame):
        raise InventoryImportError(f"Worksheet '{table['sheet']}' in '{source.name}' has no header row.")
    header = [_cell(v) for v in frame.iloc[header_index].tolist()]
    positions = {name_key(label): i for i, label in reversed(list(enumerate(header))) if label is not None}
    columns: dict[str, int] = {}
    for field_name, label in table["columns"].items():
        if name_key(label) not in positions:
            raise InventoryImportError(
                f"Worksheet '{table['sheet']}' in '{source.name}' has no column '{label}'.")
        columns[field_name] = positions[name_key(label)]
    labels = {i: text_of(label) for i, label in enumerate(header) if label is not None}
    field_labels = {f: labels[i] for f, i in columns.items()}
    name_column = columns["name"]
    others = [i for f, i in columns.items() if f != "name"]
    section_pattern = re.compile(table["section_pattern"], re.IGNORECASE) if table.get("section_pattern") else None

    rows: list[SourceRow] = []
    section: str | None = None
    for index in range(header_index + 1, len(frame)):
        cells = [_cell(v) for v in frame.iloc[index].tolist()]
        if all(c is None for c in cells):
            continue
        name = text_of(cells[name_column])
        repeated = sum(1 for i in others if name_key(cells[i]) == name_key(header[i]))
        if others and repeated * 2 >= len(others):
            if name and name_key(name) != name_key(header[name_column]):
                section = name
            continue
        if section_pattern and name and section_pattern.search(name) and all(
                c is None for i, c in enumerate(cells) if i != name_column):
            section = name
            continue
        rows.append(SourceRow(
            file=source.name, sheet=table["sheet"], row=index + 1,
            values={f: cells[i] for f, i in columns.items()},
            cells={labels[i]: jsonable(c) for i, c in enumerate(cells) if i in labels and c is not None},
            labels=field_labels, section=section,
        ))
    return rows
