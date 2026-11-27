"""Data analytics for any tabular upload.

Nothing here assumes a particular file layout. Every worksheet becomes a ``Dataset``; each column is recognised from
its header *and* its values (``profile``), and the analysis is then driven by what was recognised:

* breakdowns   - counts per category / geography column (distinct sites or vendors where the data has them),
                 totals of an amount column, rows per month;
* red flags    - one-to-many inconsistencies (a site with several locations, a vendor with several bank accounts,
                 a bank account shared by vendors, ...), duplicates, blanks in key columns, invalid coordinates,
                 unusual amounts, inconsistent spellings;
* custom checks - the same four building blocks (``group``, ``multi``, ``duplicates``, ``filter``) run on any
                 columns the user picks, so a check that was not anticipated can still be asked for.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.core.errors import FileValidationError
from app.core.text import cell_text
from app.ingest.readers import Table, UploadedFile, build_table, read_raw_sheets

MAX_DATASETS = 12
MAX_LIMIT = 2000
SEP = "\x1f"
_NUMERIC = re.compile(r"[-+(]?[\d.,\s]+\)?%?")
_DATE_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2}[ -]?[A-Za-z]{3,9}[ -]?\d{2,4}")
_ENTITY_SUFFIX = r"( ?(id|code|no|nr|num|number|ref|reference|key|name))?$"

# (role, header pattern, required type or None). First match wins; headers are compared lower-case with
# punctuation and camelCase turned into spaces ('GPS_DEC_LATITUDE' -> 'gps dec latitude').
_HEADER_ROLES: list[tuple[str, re.Pattern[str], str | None]] = [(r, re.compile(p), t) for r, p, t in (
    ("latitude", r"\blat(itude)?\b|\by ?coord", "number"),
    ("longitude", r"\blon(g|gitude)?\b|\blng\b|\bx ?coord", "number"),
    ("coordinates", r"coordinate|\bcoords?\b|\bgps\b|geo ?loc|lat ?lon", None),
    ("bank_account", r"bank.*(acc|a c\b)|\biban\b", None),
    ("bank_branch", r"branch|sort ?code|swift|\bbic\b|bank ?(code|num|no|number)", None),
    ("bank_name", r"\bbank( name)?$", None),
    ("account", r"\b(acc(oun)?t|a c) ?(no|nr|num|number|id|code)$", None),
    ("tax_id", r"\bvat\b|tax ?(no|num|number|id|ref)|\btin\b|reg(istration)? ?(no|num|number)|\bgst", None),
    ("invoice", r"invoice ?(no|nr|num|number|ref|id)$|^invoice$|document ?(no|num|number)$|voucher ?(no|number)$", None),
    ("site", r"\b(site|tower|cell)" + _ENTITY_SUFFIX + r"|\bt ?number$", None),
    ("vendor", r"\b(vendor|supplier|creditor|payee|landlord|lessor)" + _ENTITY_SUFFIX, None),
    ("party", r"\b(customer|client|employee|staff|debtor|tenant)" + _ENTITY_SUFFIX, None),
    ("geography", r"province|region|district|\bcity\b|\btown\b|municipal|suburb|\bstate\b|country|\bzone\b|cluster|"
                  r"territory|county|\barea\b|\bcircle\b", "text"),
    ("date", r"\bdate\b", "date"),
    ("amount", r"amount|\bamt\b|\bvalue\b|total|\bcost\b|price|\bpaid\b|payment|\brent(al)?\b|charge|\bfees?\b|"
               r"balance|debit|credit|\bnet\b|gross", "number"),
)]
ROLE_LABELS = {
    "site": "Site reference", "vendor": "Vendor", "party": "Party", "latitude": "Latitude", "longitude": "Longitude",
    "coordinates": "Coordinates", "bank_account": "Bank account", "bank_branch": "Bank branch", "bank_name": "Bank",
    "account": "Account reference", "tax_id": "Tax / registration no.", "invoice": "Invoice reference",
    "geography": "Geography", "date": "Date", "amount": "Amount", "identifier": "Unique identifier",
    "category": "Category", "number": "Number", "text": "Text", "empty": "Empty",
}
ENTITY_ROLES = ("site", "vendor", "party", "account")
HIGH, MEDIUM, LOW, INFO = "high", "medium", "low", "info"


def _spaced(header: str) -> str:
    h = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", header)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", h.lower()).split())


def _numbers(text: pd.Series) -> pd.Series:
    """Numeric value of each text cell ('R 1,234.50', '(100)', '12 000'); NaN where it is not a number."""
    t = text.str.replace(r"^(?:ZAR|R|\$|€|£)\s*(?=[-(\d])", "", regex=True).str.replace(r"[,\s]", "", regex=True)
    t = t.str.replace(r"^\((.+)\)$", r"-\1", regex=True)
    return pd.to_numeric(t, errors="coerce").replace([np.inf, -np.inf], np.nan)


def _fmt(v: float, decimals: int) -> str:
    return f"{v:.{decimals}f}".rstrip("0").rstrip(".") if "." in f"{v:.{decimals}f}" else f"{v:.0f}"


@dataclass
class Dataset:
    id: str
    table: Table
    columns: list[dict[str, Any]] = field(default_factory=list)  # profile of every column
    _text: dict[int, pd.Series] = field(default_factory=dict, repr=False)
    _key: dict[int, pd.Series] = field(default_factory=dict, repr=False)
    _num: dict[int, pd.Series] = field(default_factory=dict, repr=False)

    def __len__(self) -> int:
        return self.table.row_count

    @property
    def width(self) -> int:
        return len(self.table.headers)

    def name(self, i: int) -> str:
        return self.columns[i]["name"] if self.columns else self.table.headers[i]

    def text(self, i: int) -> pd.Series:
        """Column ``i`` as display text ('' for blank cells)."""
        if i not in self._text:
            self._text[i] = self.table.df[i].map(cell_text).str.replace("T00:00:00", "", regex=False)
        return self._text[i]

    def num(self, i: int) -> pd.Series:
        if i not in self._num:
            self._num[i] = _numbers(self.text(i))
        return self._num[i]

    def key(self, i: int) -> pd.Series:
        """Comparison form: case and spacing ignored; numbers compared by value (coordinates to ~1 m)."""
        if i not in self._key:
            k = self.text(i).str.upper().str.replace(r"\s+", " ", regex=True).str.strip()
            col = self.columns[i] if self.columns else {}
            if col.get("type") == "number":
                n, decimals = self.num(i), 5 if col.get("role") in ("latitude", "longitude") else 4
                k = k.where(n.isna(), n.map(lambda v: _fmt(v, decimals) if v == v else ""))
            self._key[i] = k
        return self._key[i]

    def by_role(self, *roles: str) -> list[int]:
        return [c["index"] for c in self.columns if c["role"] in roles]


# ------------------------------------------------------------------------------------------------- reading
def _detect_header(raw: pd.DataFrame, scan_rows: int) -> int:
    """Row (0-based) that looks like the header: the first row with (nearly) the most distinct text labels."""
    scores = []
    for idx in range(min(scan_rows, len(raw))):
        cells = [cell_text(v) for v in raw.iloc[idx].tolist()]
        scores.append(len({c for c in cells if c and len(c) <= 80 and not _NUMERIC.fullmatch(c)}))
    best = max(scores, default=0)
    return next((i for i, s in enumerate(scores) if s >= max(1, 0.8 * best)), -1) if best else -1


def load_datasets(files: list[UploadedFile], allowed: set[str], scan_rows: int) -> tuple[list[Dataset], list[str]]:
    datasets, warnings = [], []
    for f in files:
        for sheet, raw in read_raw_sheets(f, allowed).items():
            idx = _detect_header(raw, scan_rows)
            table = build_table(f.name, sheet, raw, idx, {}) if idx >= 0 else None
            if table is None or not table.row_count or not table.headers:
                warnings.append(f"'{f.name}' [{sheet}] has no data rows and was skipped.")
                continue
            if len(datasets) == MAX_DATASETS:
                warnings.append(f"Only the first {MAX_DATASETS} worksheets are analysed; '{f.name}' [{sheet}] was skipped.")
                continue
            seen: dict[str, int] = {}
            for i, h in enumerate(table.headers):  # blank and repeated headers get usable names
                h = h or f"Column {i + 1}"
                seen[h] = seen.get(h, 0) + 1
                table.headers[i] = h if seen[h] == 1 else f"{h} ({seen[h]})"
            ds = Dataset(f"d{len(datasets)}", table)
            ds.columns = profile(ds)
            datasets.append(ds)
    if not datasets:
        raise FileValidationError("No worksheet with a header row and data rows was found in the uploaded files.",
                                  details=warnings)
    return datasets, warnings


# ----------------------------------------------------------------------------------------------- profiling
def _column_type(ds: Dataset, i: int, nb: pd.Series) -> tuple[str, bool]:
    """('number' | 'date' | 'text', has decimals)."""
    sample = nb.head(400)
    if sample.str.fullmatch(f"(?:{_DATE_TEXT.pattern})" + r"([T ][\d:.]+)?").mean() >= 0.9:
        return "date", False
    n = ds.num(i)[nb.index]
    # Codes with leading zeros ('00123') are identifiers, not numbers.
    if n.notna().mean() >= 0.95 and nb.str.match(r"0\d").mean() < 0.05:
        return "number", bool(((n.dropna() % 1) != 0).mean() > 0.05)
    return "text", False


def profile(ds: Dataset) -> list[dict[str, Any]]:
    rows, cols = len(ds), []
    for i, header in enumerate(ds.table.headers):
        text = ds.text(i)
        nb = text[text != ""]
        col: dict[str, Any] = {"index": i, "name": header, "filled": int(len(nb)),
                               "filled_pct": round(100 * len(nb) / rows, 1) if rows else 0.0}
        if nb.empty:
            cols.append({**col, "type": "text", "role": "empty", "distinct": 0, "top": [], "decimals": False})
            continue
        ctype, decimals = _column_type(ds, i, nb)
        counts = nb.str.upper().str.strip().value_counts()
        distinct = int(len(counts))
        col.update(type=ctype, decimals=decimals, distinct=distinct)

        spaced, role = _spaced(header), None
        for r, pattern, needs in _HEADER_ROLES:
            if pattern.search(spaced) and (needs is None or needs == ctype):
                role = r
                break
        if role is None:  # recognised from the values alone
            if ctype == "date":
                role = "date"
            elif nb.head(400).str.fullmatch(r"\s*-?\d{1,3}\.\d+\s*[,;]\s*-?\d{1,3}\.\d+\s*").mean() >= 0.9:
                role = "coordinates"
            elif distinct >= 0.98 * len(nb) and len(nb) > 20 and not decimals:
                role = "identifier"
            elif distinct <= 60 and (distinct <= 0.2 * len(nb) or len(nb) <= 50) and not decimals:
                role = "category"
            else:
                role = "number" if ctype == "number" else "text"
        col["role"] = role
        first = nb.groupby(nb.str.upper().str.strip(), sort=False).first()  # original spelling of each value
        col["top"] = [{"value": first[k][:60], "count": int(c)} for k, c in counts.head(5).items()]
        if ctype == "number":
            n = ds.num(i).dropna()
            col["stats"] = {"min": float(n.min()), "max": float(n.max()), "mean": round(float(n.mean()), 4),
                            "sum": round(float(n.sum()), 2)}
        cols.append(col)

    # Unlabelled coordinate pair: two decimal columns in range, e.g. '-26.2041' next to '28.0473'.
    if not any(c["role"] in ("latitude", "longitude", "coordinates") for c in cols):
        geo = [c for c in cols if c["role"] == "number" and c["decimals"] and -180 <= c["stats"]["min"]
               and c["stats"]["max"] <= 180 and (ds.text(c["index"]).str.contains(r"\.\d{3,}").mean() >= 0.5)]
        if len(geo) == 2:
            a, b = geo
            if max(abs(a["stats"]["min"]), abs(a["stats"]["max"])) > 90:
                a, b = b, a
            a["role"], b["role"] = "latitude", "longitude"
    for c in cols:
        c["role_label"] = ROLE_LABELS[c["role"]]
    return cols


# ------------------------------------------------------------------------------------------------- queries
def _join(parts: list[pd.Series]) -> pd.Series:
    out = parts[0]
    for p in parts[1:]:
        out = out + SEP + p
    return out


def _any_filled(ds: Dataset, cols: list[int]) -> pd.Series:
    return pd.concat([ds.key(i) != "" for i in cols], axis=1).any(axis=1)


def _all_filled(ds: Dataset, cols: list[int]) -> pd.Series:
    return pd.concat([ds.key(i) != "" for i in cols], axis=1).all(axis=1)


def _names(ds: Dataset, cols: list[int]) -> str:
    return " + ".join(ds.name(i) for i in cols)


def _result(title: str, columns: list[str], rows: list[list[Any]], total: int, note: str = "", **extra: Any) -> dict[str, Any]:
    return {"title": title, "columns": columns, "rows": rows, "total": int(total), "truncated": total > len(rows),
            "note": note, **extra}


def q_multi(ds: Dataset, keys: list[int], values: list[int], limit: int = 500) -> dict[str, Any]:
    """Keys that carry more than one distinct value (combination) of the value columns. Blank values are ignored."""
    mask = _all_filled(ds, keys) & _any_filled(ds, values)
    f = pd.DataFrame({"k": _join([ds.key(i) for i in keys])[mask], "v": _join([ds.key(i) for i in values])[mask]})
    f["pos"] = np.flatnonzero(mask.to_numpy())
    pairs = f.drop_duplicates(["k", "v"])
    per_key = pairs.groupby("k", sort=False).size()
    bad = per_key[per_key > 1].sort_values(ascending=False, kind="stable")
    top = bad.head(limit)
    rows_per = f[f["k"].isin(top.index)].groupby("k", sort=False).size()
    positions = pairs[pairs["k"].isin(top.index)].groupby("k", sort=False)["pos"].apply(list)
    rows = []
    for k, cnt in top.items():
        pos = positions[k]
        shown = ["  /  ".join(ds.text(i).iat[p] or "—" for i in values) for p in pos[:8]]
        rows.append([ds.text(i).iat[pos[0]] for i in keys]
                    + [int(cnt), "   ;   ".join(shown) + (" …" if len(pos) > 8 else ""), int(rows_per[k])])
    title = f"{_names(ds, keys)} with more than one {_names(ds, values)}"
    note = f"{len(bad):,} of {len(per_key):,} distinct {_names(ds, keys)} values have more than one {_names(ds, values)}."
    return _result(title, [ds.name(i) for i in keys] + ["Different values", _names(ds, values), "Rows"], rows,
                   len(bad), note, groups=int(len(per_key)))


def q_group(ds: Dataset, by: list[int], op: str = "rows", column: int | None = None, limit: int = 500) -> dict[str, Any]:
    """Count rows, count distinct values of a column, or total / average a number column, per group."""
    f = pd.DataFrame({"k": _join([ds.key(i) for i in by]), "pos": np.arange(len(ds))})
    groups = f.groupby("k", sort=False)
    if op == "rows":
        s, label = groups.size(), "Rows"
    elif op == "distinct":
        f["m"] = ds.key(column)
        s = f[f["m"] != ""].groupby("k", sort=False)["m"].nunique().reindex(groups.size().index, fill_value=0)
        label = f"Distinct {ds.name(column)}"
    else:
        f["m"] = ds.num(column)
        s = f.groupby("k", sort=False)["m"].sum() if op == "sum" else f.groupby("k", sort=False)["m"].mean()
        label = f"{'Total' if op == 'sum' else 'Average'} {ds.name(column)}"
    s = s.fillna(0).sort_values(ascending=False, kind="stable")
    first = f.drop_duplicates("k").set_index("k")["pos"]
    grand = float(s.sum())
    share = op in ("rows", "sum") and grand > 0
    rows = []
    for k, v in s.head(limit).items():
        v = int(v) if op in ("rows", "distinct") else round(float(v), 2)
        rows.append([ds.text(i).iat[first[k]] or "(blank)" for i in by] + [v] + ([round(100 * v / grand, 1)] if share else []))
    return _result(f"{label} by {_names(ds, by)}", [ds.name(i) for i in by] + [label] + (["Share %"] if share else []),
                   rows, len(s), f"{len(s):,} groups.", grand_total=round(grand, 2) if op != "avg" else None)


def q_duplicates(ds: Dataset, keys: list[int], limit: int = 500) -> dict[str, Any]:
    """Value combinations of the chosen columns that occur on more than one row."""
    mask = _any_filled(ds, keys)
    f = pd.DataFrame({"k": _join([ds.key(i) for i in keys])[mask], "pos": np.flatnonzero(mask.to_numpy())})
    size = f.groupby("k", sort=False).size()
    dup = size[size > 1].sort_values(ascending=False, kind="stable")
    first = f.drop_duplicates("k").set_index("k")["pos"]
    rows = [[ds.text(i).iat[first[k]] for i in keys] + [int(c)] for k, c in dup.head(limit).items()]
    extra = int((dup - 1).sum())
    return _result(f"Repeated {_names(ds, keys)}", [ds.name(i) for i in keys] + ["Occurrences"], rows, len(dup),
                   f"{len(dup):,} repeated values covering {extra + len(dup):,} rows ({extra:,} more than once).", extra_rows=extra)


FILTER_OPS = {"blank": "is blank", "not_blank": "is not blank", "equals": "equals", "contains": "contains",
              "gt": "is greater than", "lt": "is less than"}


def q_filter(ds: Dataset, column: int, op: str, value: str = "", limit: int = 500) -> dict[str, Any]:
    """Rows where a column meets a condition; every column of those rows is returned."""
    key = ds.key(column)
    if op == "blank":
        mask = key == ""
    elif op == "not_blank":
        mask = key != ""
    elif op in ("gt", "lt"):
        target = _numbers(pd.Series([value])).iat[0]
        if target != target:
            raise FileValidationError("Enter a number to compare with.")
        mask = ds.num(column) > target if op == "gt" else ds.num(column) < target
    else:
        needle = " ".join(value.upper().split())
        mask = key == needle if op == "equals" else key.str.contains(needle, regex=False)
    pos = np.flatnonzero(mask.to_numpy())
    shown = list(range(min(ds.width, 30)))
    rows = [[ds.table.row_numbers[p]] + [ds.text(i).iat[p] for i in shown] for p in pos[:limit]]
    cond = FILTER_OPS[op] + (f" {value}" if op not in ("blank", "not_blank") else "")
    return _result(f"Rows where {ds.name(column)} {cond}", ["Row"] + [ds.name(i) for i in shown], rows, len(pos),
                   f"{len(pos):,} of {len(ds):,} rows.")


def run_query(ds: Dataset, spec: dict[str, Any]) -> dict[str, Any]:
    """Run one check described by ``spec`` (see the module docstring); column positions are validated here."""
    kind, limit = spec.get("type"), max(1, min(int(spec.get("limit") or 500), MAX_LIMIT))
    keys, values, column = list(spec.get("keys") or []), list(spec.get("values") or []), spec.get("column")
    for i in keys + values + ([column] if column is not None else []):
        if not isinstance(i, int) or not 0 <= i < ds.width:
            raise FileValidationError("A selected column does not exist in this data.")
    op = spec.get("op") or "rows"
    if kind == "multi":
        if not keys or not values or set(keys) & set(values):
            raise FileValidationError("Choose the column(s) to check and different column(s) that should have one value each.")
        out = q_multi(ds, keys, values, limit)
    elif kind == "group":
        if not keys or op not in ("rows", "distinct", "sum", "avg") or (op != "rows" and column is None):
            raise FileValidationError("Choose the column(s) to group by and what to measure.")
        out = q_group(ds, keys, op, column, limit)
    elif kind == "duplicates":
        if not keys:
            raise FileValidationError("Choose the column(s) to look for repeated values in.")
        out = q_duplicates(ds, keys, limit)
    elif kind == "filter":
        if column is None or op not in FILTER_OPS:
            raise FileValidationError("Choose a column and a condition.")
        out = q_filter(ds, column, op, str(spec.get("value") or ""), limit)
    else:
        raise FileValidationError("Unknown check type.")
    out["query"] = {"dataset": ds.id, "type": kind, "keys": keys, "values": values, "op": op, "column": column,
                    "value": spec.get("value") or ""}
    return out


# ------------------------------------------------------------------------------------------- auto analysis
class _Findings:
    def __init__(self, ds: Dataset):
        self.ds, self.items, self.checked = ds, [], set()

    def add(self, severity: str, title: str, detail: str, count: int, query: dict[str, Any] | None = None,
            examples: list[str] | None = None) -> None:
        if query:
            query = {"dataset": self.ds.id, **query}
        self.items.append({"severity": severity, "title": title, "detail": detail, "count": int(count),
                           "query": query, "examples": examples or []})

    def multi(self, severity: str, keys: list[int], values: list[int], title: str | None = None, why: str = "") -> None:
        """Flag keys with more than one value; every (keys, values) pair is checked at most once."""
        sig = (tuple(keys), tuple(values))
        if sig in self.checked or set(keys) & set(values):
            return
        self.checked.add(sig)
        res = q_multi(self.ds, keys, values, limit=3)
        if res["total"]:
            examples = [f"{' / '.join(map(str, r[:len(keys)]))}: {r[len(keys) + 1]}"[:220] for r in res["rows"]]
            self.add(severity, title or res["title"], res["note"] + (f" {why}" if why else ""), res["total"],
                     {"type": "multi", "keys": keys, "values": values}, examples)


def _key_column(ds: Dataset, role: str) -> int | None:
    """The column that identifies a ``role`` entity: an id/code column is preferred over a name column."""
    cols = [c for c in ds.columns if c["role"] == role and c["filled_pct"] >= 50]
    cols.sort(key=lambda c: (bool(re.search(r"name|desc", c["name"], re.I)), c["index"]))
    return cols[0]["index"] if cols else None


def _one_to_many(ds: Dataset, f: _Findings) -> None:
    site, vendor = _key_column(ds, "site"), _key_column(ds, "vendor")
    lat, lon = ds.by_role("latitude")[:1], ds.by_role("longitude")[:1]
    location = lat + lon if lat and lon else ds.by_role("coordinates")[:1]

    if site is not None:
        if location:
            f.multi(HIGH, [site], location, f"{ds.name(site)} with more than one location",
                    "One site should have a single set of coordinates.")
            f.multi(MEDIUM, location, [site], f"Locations shared by more than one {ds.name(site)}",
                    "Possible duplicate site records or co-located sites.")
        for g in ds.by_role("geography"):
            f.multi(MEDIUM, [site], [g])
        for other in ds.by_role("site", "account"):
            if other != site:
                f.multi(MEDIUM, [site], [other])
                f.multi(MEDIUM, [other], [site])
    if vendor is not None:
        for b in ds.by_role("bank_account"):
            f.multi(HIGH, [vendor], [b], f"{ds.name(vendor)} with more than one {ds.name(b)}",
                    "Several bank accounts for one vendor is a payment-redirection risk; confirm each is genuine.")
            f.multi(HIGH, [b], [vendor], f"{ds.name(b)} shared by more than one {ds.name(vendor)}",
                    "Different vendors paid into the same account can indicate duplicate or fictitious vendors.")
        for t in ds.by_role("tax_id"):
            f.multi(MEDIUM, [vendor], [t])
            f.multi(MEDIUM, [t], [vendor], why="The same registration under several vendors suggests duplicate vendor records.")
        for other in ds.by_role("vendor", "bank_branch", "bank_name"):
            if other != vendor:
                f.multi(MEDIUM, [vendor], [other])
                if ds.columns[other]["role"] == "vendor":
                    f.multi(MEDIUM, [other], [vendor])

    # Data-driven: any attribute that is normally single-valued per entity but is not for a few of them.
    budget = 60
    for key in [k for k in (site, vendor, _key_column(ds, "party"), _key_column(ds, "account")) if k is not None]:
        if ds.columns[key]["distinct"] >= 0.98 * ds.columns[key]["filled"]:
            continue  # every value occurs once: nothing can be inconsistent
        for c in ds.columns:
            a = c["index"]
            if a == key or budget == 0 or c["role"] in ("empty", "amount", "date", "identifier", "number") \
                    or c["distinct"] > 0.5 * c["filled"] or ((key,), (a,)) in f.checked:
                continue
            budget -= 1
            k, v = ds.key(key), ds.key(a)
            m = (k != "") & (v != "")
            per = pd.DataFrame({"k": k[m], "v": v[m]}).drop_duplicates().groupby("k", sort=False).size()
            bad = int((per > 1).sum())
            if 0 < bad <= 0.05 * len(per) and len(per) >= 20:
                f.multi(LOW, [key], [a], why="Almost every other value has exactly one, so these look like inconsistencies.")


def _quality(ds: Dataset, f: _Findings) -> None:
    rows = len(ds)
    all_cols = list(range(ds.width))
    dup = int(pd.DataFrame({i: ds.key(i) for i in all_cols}).duplicated().sum())
    if dup:
        f.add(MEDIUM, "Duplicate rows", f"{dup:,} rows repeat an earlier row in every column (ignoring case and spacing).", dup,
              {"type": "duplicates", "keys": all_cols[:30]})

    invoice, vendor = ds.by_role("invoice")[:1], _key_column(ds, "vendor")
    amount = ds.by_role("amount")[:1]
    if invoice:
        keys = ([vendor] if vendor is not None else []) + invoice
        if amount:
            res = q_duplicates(ds, keys + amount, limit=3)
            if res["total"]:
                f.add(HIGH, "Possible duplicate payments",
                      f"{res['total']:,} combinations of {_names(ds, keys + amount)} appear more than once "
                      f"({res['extra_rows']:,} repeat rows).", res["total"], {"type": "duplicates", "keys": keys + amount},
                      [" / ".join(map(str, r[:-1])) + f" × {r[-1]}" for r in res["rows"]])
        res = q_duplicates(ds, keys, limit=3)
        if res["total"]:
            f.add(LOW if amount else MEDIUM, f"Repeated {_names(ds, keys)}", res["note"], res["total"],
                  {"type": "duplicates", "keys": keys}, [" / ".join(map(str, r[:-1])) + f" × {r[-1]}" for r in res["rows"]])

    for c in ds.columns:
        i, role, name = c["index"], c["role"], c["name"]
        blank = rows - c["filled"]
        if role == "empty":
            continue
        key_roles = ENTITY_ROLES + ("invoice", "bank_account", "latitude", "longitude", "coordinates")
        if blank and role in key_roles:
            f.add(MEDIUM if blank > 0.05 * rows else LOW, f"{name} is blank on {blank:,} rows",
                  f"{round(100 * blank / rows, 1)}% of rows have no {name}.", blank, {"type": "filter", "column": i, "op": "blank"})
        if role in ("latitude", "longitude"):
            n, bound = ds.num(i), 90 if role == "latitude" else 180
            bad = int(((n.abs() > bound) | (n == 0)).sum()) + int((n.isna() & (ds.key(i) != "")).sum())
            if bad:
                f.add(MEDIUM, f"Invalid {name} values", f"{bad:,} values are zero, not numeric or outside ±{bound}.", bad)
        if role == "amount":
            n = ds.num(i).dropna()
            neg, zero = int((n < 0).sum()), int((n == 0).sum())
            if neg:
                f.add(LOW, f"Negative {name}", f"{neg:,} rows have a negative value (credits or reversals).", neg,
                      {"type": "filter", "column": i, "op": "lt", "value": "0"})
            if zero:
                f.add(INFO, f"Zero {name}", f"{zero:,} rows have a value of zero.", zero,
                      {"type": "filter", "column": i, "op": "equals", "value": "0"})
            if len(n) >= 20:
                q1, q3 = n.quantile(0.25), n.quantile(0.75)
                limit = q3 + 3 * (q3 - q1)
                high = int((n > limit).sum())
                if q3 > q1 and 0 < high <= 0.05 * len(n):
                    f.add(LOW, f"Unusually large {name}", f"{high:,} rows are above {limit:,.2f}, far outside the typical "
                          f"range ({q1:,.2f} to {q3:,.2f} for the middle half).", high,
                          {"type": "filter", "column": i, "op": "gt", "value": f"{limit:.2f}"})
        if role in ("category", "geography", "bank_name") and c["type"] == "text":
            t = ds.text(i)
            t = t[t != ""]
            loose = t.str.upper().str.replace(r"[^A-Z0-9]", "", regex=True)
            spellings = pd.DataFrame({"n": loose, "t": t.str.strip()}).drop_duplicates().groupby("n", sort=False)["t"].apply(list)
            variants = spellings[spellings.map(len) > 1]
            if len(variants):
                f.add(LOW, f"Inconsistent spelling in {name}", f"{len(variants):,} values are written in more than one way "
                      "(case, spacing or punctuation), which splits them in any breakdown.", len(variants),
                      {"type": "group", "keys": [i], "op": "rows"}, ["  =  ".join(v[:4]) for v in variants.head(3)])
    empty = [c["name"] for c in ds.columns if c["role"] == "empty"]
    if empty:
        f.add(INFO, f"{len(empty)} empty column{'s' if len(empty) != 1 else ''}", ", ".join(empty[:12]) + (" …" if len(empty) > 12 else ""), len(empty))


def _chart(ds: Dataset, by: int, op: str, column: int | None) -> dict[str, Any]:
    res = q_group(ds, [by], op, column, limit=15)
    items = [{"label": str(r[0]), "value": r[1]} for r in res["rows"]]
    return {"title": res["title"], "measure": res["columns"][1], "items": items, "groups": res["total"],
            "query": {"dataset": ds.id, "type": "group", "keys": [by], "op": op, "column": column}}


def _breakdowns(ds: Dataset) -> list[dict[str, Any]]:
    entity = _key_column(ds, "site")
    if entity is None:
        entity = _key_column(ds, "vendor")
    dims = [c for c in ds.columns if c["role"] in ("geography", "category", "bank_name") and 2 <= c["distinct"] <= 200]
    dims.sort(key=lambda c: (c["role"] != "geography", c["distinct"]))
    charts = []
    for c in dims[:8]:
        if entity is not None and entity != c["index"]:
            charts.append(_chart(ds, c["index"], "distinct", entity))
        else:
            charts.append(_chart(ds, c["index"], "rows", None))
    amount = ds.by_role("amount")[:1]
    for c in dims[:2] if amount else []:
        charts.append(_chart(ds, c["index"], "sum", amount[0]))
    for d in ds.by_role("date")[:1]:  # rows per month, oldest first
        text = ds.text(d)
        try:
            when = pd.to_datetime(text.where(text != ""), errors="coerce", format="mixed", dayfirst=True)
        except (TypeError, ValueError):
            when = pd.to_datetime(text.where(text != ""), errors="coerce")
        months = when.dropna().dt.strftime("%Y-%m").value_counts().sort_index().tail(24)
        if len(months) >= 2:
            charts.append({"title": f"Rows per month ({ds.name(d)})", "measure": "Rows", "ordered": True, "groups": int(len(months)),
                           "items": [{"label": k, "value": int(v)} for k, v in months.items()], "query": None})
    return charts


def analyse(ds: Dataset) -> dict[str, Any]:
    f = _Findings(ds)
    _one_to_many(ds, f)
    _quality(ds, f)
    order = {HIGH: 0, MEDIUM: 1, LOW: 2, INFO: 3}
    findings = sorted(f.items, key=lambda x: order[x["severity"]])
    cells = len(ds) * ds.width
    highlights = []
    for role in ("site", "vendor", "party"):
        k = _key_column(ds, role)
        if k is not None:
            highlights.append({"label": f"Distinct {ds.name(k)}", "value": ds.columns[k]["distinct"]})
    for a in ds.by_role("amount")[:2]:
        highlights.append({"label": f"Total {ds.name(a)}", "value": ds.columns[a]["stats"]["sum"]})
    return {
        "id": ds.id, "file": ds.table.file_name, "sheet": ds.table.sheet_name, "header_row": ds.table.header_row,
        "rows": len(ds), "column_count": ds.width, "columns": ds.columns,
        "completeness_pct": round(100 * sum(c["filled"] for c in ds.columns) / cells, 1) if cells else 0.0,
        "highlights": highlights, "findings": findings, "breakdowns": _breakdowns(ds),
        "flag_counts": {s: sum(1 for x in findings if x["severity"] == s) for s in order},
    }


@dataclass
class Analysis:
    datasets: list[Dataset]
    report: dict[str, Any]

    def dataset(self, dataset_id: str) -> Dataset:
        ds = next((d for d in self.datasets if d.id == dataset_id), None)
        if ds is None:
            raise FileValidationError("That data is no longer available; analyse the files again.")
        return ds


def run_analysis(files: list[UploadedFile], allowed: set[str], scan_rows: int) -> Analysis:
    datasets, warnings = load_datasets(files, allowed, scan_rows)
    return Analysis(datasets, {"datasets": [analyse(ds) for ds in datasets], "warnings": warnings})
