"""Field extraction from invoice text.

OCR output often loses the spaces between words ("InvoiceNo:PN-100234", "StandardBankBranchCode:051001"), so every
label pattern allows optional whitespace between its words. Each extracted field keeps the line it came from as
evidence, so a reviewer can see why a value was read.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass
from typing import Any

FIELDS = ("invoice_number", "invoice_date", "vendor_name", "amount", "bank_name", "branch_code", "account_number")


@dataclass
class Found:
    value: Any
    evidence: str  # the text line the value was read from
    method: str = "label"  # "label" | "layout" | "document scan" | "account number label"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ----------------------------------------------------------------------------------------------- numbers / dates
# Thousands groups must be exactly three digits, so adjacent numbers ('15 000.00 1 725.00') are not merged.
_MONEY = re.compile(r"(?<![\d.,])\(?-?(?:\d{1,3}(?:[ ,. ']\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\)?(?!\d)")


def parse_money(text: str) -> float | None:
    """'R 12,345.67', '12 345,67', '(1 000.00)', '1.234.567,00' -> float."""
    t = re.sub(r"^(?:ZAR|R)\s*", "", text.strip(), flags=re.I)
    t = t.replace(" ", "").replace(" ", "").replace("'", "")
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-")
    t = t.strip("()-")
    if not t or not re.fullmatch(r"[\d,.]+", t):
        return None
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(",", ".")
    elif "," in t:
        t = t.replace(",", ".") if re.search(r",\d{2}$", t) and t.count(",") == 1 else t.replace(",", "")
    elif t.count(".") > 1:
        head, _, tail = t.rpartition(".")
        t = head.replace(".", "") + ("." + tail if len(tail) == 2 else tail)
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _amounts_after(line: str, start: int) -> list[float]:
    """Money values on ``line`` after position ``start``; values with cents are preferred over bare integers."""
    tail = line[start:]
    vals = []
    for m in _MONEY.finditer(tail):
        token = m.group(0)
        if re.search(r"%", tail[m.end(): m.end() + 2]):  # 'VAT 15%'
            continue
        v = parse_money(token)
        if v is not None:
            vals.append((bool(re.search(r"[.,]\d{2}\)?$", token.strip())), v))
    with_cents = [v for c, v in vals if c]
    return with_cents or [v for _, v in vals]


_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|august|september|october|november|december"
_DATE = re.compile(
    rf"(\d{{4}}[/.-]\d{{1,2}}[/.-]\d{{1,2}}|\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{1,2}}\s*(?:{_MONTHS})\.?\s*,?\s*\d{{2,4}}|(?:{_MONTHS})\.?\s*\d{{1,2}},?\s*\d{{4}})",
    re.I,
)
_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y",
                 "%d-%b-%Y", "%d-%B-%Y", "%d/%b/%Y", "%d.%b.%Y", "%d-%b-%y",
                 "%d%b%Y", "%d%B%Y", "%d%b%y", "%b%d%Y", "%B%d%Y")


def parse_date(text: str) -> str | None:
    t = re.sub(r"[\s,]", "", text).replace("Sept", "Sep").replace("sept", "sep")
    for f in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(t.rstrip("."), f).date().isoformat()
        except ValueError:
            continue
    return None


# ----------------------------------------------------------------------------------------------------- labels
def _lab(*words: str) -> str:
    """Label words separated by optional whitespace (OCR often drops spaces)."""
    return r"\s*".join(words)


_INV_LABEL = re.compile(
    r"(?:tax\s*)?inv(?:oice)?\.?\s*(?:no\b\.?|nr\.?|number|num\b|#|ref(?:erence)?(?:\s*no\.?)?)\s*[:#.\-]?\s*", re.I
)
_INV_LABEL_COLON = re.compile(r"\binvoice\s*[:#]\s*", re.I)
_INV_VALUE = re.compile(r"[A-Z0-9][A-Z0-9\-/_.]{1,29}", re.I)

_DATE_LABEL = re.compile(r"(?:invoice|tax\s*invoice|document|issue)?\s*date\s*(?:of\s*issue)?\s*[:.]?\s*", re.I)

# Total payable, most specific first. 'Sub total' and VAT lines are excluded separately.
_AMOUNT_LABELS = [re.compile(p, re.I) for p in (
    _lab("(?:total|amount|balance)", r"(?:amount\s*)?", "(?:due|payable|owing)"),
    _lab("grand", "total"),
    _lab("invoice", "total"),
    _lab("total", r"(?:amount\s*)?\(?", "incl"),
    _lab("total", "amount"),
    _lab("amount", r"(?:to\s*be\s*)?paid"),
    r"\btotal\b",
)]
_NOT_TOTAL = re.compile(r"sub\s*-?\s*total|vat\s*(?:amount|@|\d|total)|excl|discount|previous|before", re.I)

_VENDOR_LABELS = [re.compile(p + r"\s*[:\-]\s*(.+)", re.I) for p in (
    r"\b(?:supplier|vendor|landlord|lessor|payee|service\s*provider)\s*(?:name)?",
    r"\b(?:account\s*holder|account\s*name|beneficiary)\s*(?:name)?",
    r"\b(?:from|company\s*name|issued\s*by|remit\s*to)",
)]
_COMPANY = re.compile(r"\(?\bpty\)?\s*\(?ltd\b|\bltd\b|\blimited\b|\binc\b|\bcc\b|\btrust\b|\bholdings\b|\bproperties\b|\bmunicipality\b|\bcouncil\b", re.I)
_CUSTOMER_BLOCK = re.compile(r"bill\s*to|invoice\s*to|sold\s*to|customer|deliver\s*to|ship\s*to|client", re.I)
_NOT_VENDOR = re.compile(r"^(tax\s*)?invoice\b|statement|page\s*\d|^date\b|vat\s*(?:reg|no)", re.I)

# Canonical bank names and the spellings they are recognised by (compared without spaces).
BANKS = {
    "ABSA Bank": ("absa",),
    "Standard Bank": ("standardbank", "stanbic"),
    "First National Bank": ("firstnationalbank", "fnb"),
    "Nedbank": ("nedbank",),
    "Capitec Bank": ("capitec",),
    "Investec Bank": ("investec",),
    "African Bank": ("africanbank",),
    "TymeBank": ("tymebank", "tyme"),
    "Discovery Bank": ("discoverybank",),
    "Bidvest Bank": ("bidvestbank",),
    "Sasfin Bank": ("sasfin",),
    "Mercantile Bank": ("mercantile",),
}
_BRANCH = re.compile(r"(?:branch|sort|universal\s*branch|bank)\s*(?:code|no\b\.?|number|num\b)\s*[:.]?\s*(\d{4,6})(?!\d)", re.I)
_ACCOUNT = re.compile(
    r"(?:bank\s*)?(?:account|acc|a/c)\s*(?:no\b\.?|nr\.?|number|num\b|#)?\s*[:.]?\s*(\d[\d \-]{4,22}\d)", re.I
)
_ACCOUNT_NOT = re.compile(r"customer|client|your|vat|reference|ref\b|holder|name|type", re.I)
# Some invoices print the invoice number under an 'Account Number' label; such values are invoice-number candidates.
_ACCOUNT_LABEL = re.compile(
    r"(?:(?:account|acct|acc|a/c)\s*(?:no\b\.?|nr\b\.?|number|num\b|#)|\baccount\s*(?=[:#]))\s*[:#.\-]?\s*", re.I
)
_SPACED_DIGITS = re.compile(r"\d[\d \-]{4,22}\d")
ACCOUNT_LABEL_METHOD = "account number label"


def bank_key(name: str | None) -> str | None:
    """Canonical bank name for any recognised spelling."""
    if not name:
        return None
    compact = re.sub(r"[^a-z]", "", name.lower())
    for canon, keys in BANKS.items():
        if any(k in compact for k in keys):
            return canon
    return None


def _clean_name(text: str) -> str:
    text = re.split(r"\s{2,}|\t|\s\|\s", text.strip())[0]
    text = re.sub(r"\s*(?:vat|reg(?:istration)?)\s*(?:no|number|#).*$", "", text, flags=re.I)
    return text.strip(" :-,.;|")[:80]


# ----------------------------------------------------------------------------------------------------- fields
def _invoice_number(lines: list[str]) -> Found | None:
    for pattern in (_INV_LABEL, _INV_LABEL_COLON):
        for i, line in enumerate(lines):
            for m in pattern.finditer(line):
                rest = line[m.end():]
                if re.match(r"\s*date", rest, re.I):
                    continue
                v = _INV_VALUE.match(rest.strip())
                if not v and i + 1 < len(lines) and not rest.strip():  # value on the next line (table layout)
                    v = _INV_VALUE.match(lines[i + 1].strip())
                if v and re.search(r"\d", v.group(0)):
                    return Found(v.group(0).strip(".-/_"), line)
    return None


def _account_labelled(lines: list[str]) -> list[Found]:
    """Every value printed under an 'Account Number' label, in document order."""
    found: list[Found] = []
    for i, line in enumerate(lines):
        for m in _ACCOUNT_LABEL.finditer(line):
            rest, evidence = line[m.end():].strip(), line
            if not rest and i + 1 < len(lines):  # value on the next line (table layout)
                rest, evidence = lines[i + 1].strip(), f"{line} {lines[i + 1]}"
            values = []
            if d := _SPACED_DIGITS.match(rest):  # '1234 5678 90'
                values.append(re.sub(r"\D", "", d.group(0)))
            if (v := _INV_VALUE.match(rest)) and re.search(r"\d", v.group(0)):
                values.append(v.group(0).strip(".-/_"))
            for value in values:
                if value not in [f.value for f in found]:
                    found.append(Found(value, evidence, ACCOUNT_LABEL_METHOD))
    return found


def _key(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def _invoice_date(lines: list[str]) -> Found | None:
    ranked = sorted(range(len(lines)), key=lambda i: 0 if re.search(r"invoice\s*date|date\s*of\s*issue", lines[i], re.I) else 1)
    for i in ranked:
        line = lines[i]
        if re.search(r"due|payment\s*date|period|from|to\b", line, re.I) and not re.search(r"invoice\s*date", line, re.I):
            continue
        m = _DATE_LABEL.search(line)
        if not m:
            continue
        d = _DATE.search(line, m.end())
        if d and (iso := parse_date(d.group(0))):
            return Found(iso, line)
    return None


def _amount(lines: list[str]) -> Found | None:
    for pattern in _AMOUNT_LABELS:
        best: tuple[float, str] | None = None
        for i, line in enumerate(lines):
            m = pattern.search(line)
            if not m or (_NOT_TOTAL.search(line) and not re.search(r"incl", line, re.I)):
                continue
            vals = _amounts_after(line, m.end())
            if not vals and i + 1 < len(lines):  # amount printed on the next line
                vals = _amounts_after(lines[i + 1], 0)
            if vals:
                v = vals[-1]
                # Several 'total due' lines (e.g. summary + remittance slip): keep the largest.
                if best is None or v > best[0]:
                    best = (v, line)
        if best:
            return Found(round(best[0], 2), best[1])
    return None


def _vendor(lines: list[str], text_compact: str) -> Found | None:
    for pattern in _VENDOR_LABELS:
        for line in lines:
            m = pattern.search(line)
            if m:
                name = _clean_name(m.group(1))
                if _plausible_name(name):
                    return Found(name, line)
    # Layout fallback: the first company-like line near the top that is not in the customer block.
    skip = 0
    for line in lines[:15]:
        if _CUSTOMER_BLOCK.search(line):
            skip = 3
            continue
        if skip:
            skip -= 1
            continue
        if _COMPANY.search(line) and not _NOT_VENDOR.search(line) and _plausible_name(_clean_name(line)):
            return Found(_clean_name(line), line, "layout")
    return None


# Words of totals, dates and table headings: a 'name' made of these is a misread label, not a vendor.
_NOT_A_NAME = re.compile(r"sub\s*-?\s*total|total|taxes|\btax\b|\bvat\b|amount|balance|invoice|\bdate\b|payment|"
                         r"\bdue\b|page\s*\d|description|quantity|statement|account\s*(?:no|number)", re.I)


def _plausible_name(name: str) -> bool:
    """False for fragments such as 'TO' or 'Subtotalbeforetaxes' that a label pattern can pick up."""
    return len(re.sub(r"[^A-Za-z]", "", name)) >= 4 and not _NOT_A_NAME.search(name)


def _bank(lines: list[str], exclude: frozenset[str] = frozenset()) -> tuple[Found | None, Found | None, Found | None]:
    """Bank name, branch code and account number. ``exclude``: digit strings that are not the bank account."""
    bank = branch = account = None
    bank_line = None
    for i, line in enumerate(lines):
        m = re.search(r"bank\s*(?:name)?\s*[:\-]\s*(.+)", line, re.I)
        name = bank_key(m.group(1)) if m else None
        if not name:
            name = bank_key(line)
        if name:
            bank, bank_line = Found(name, line), i
            break
    # Search near the bank details first, then the whole document.
    near = list(range(max(0, (bank_line or 0) - 3), min(len(lines), (bank_line or 0) + 8))) if bank_line is not None else []
    order = near + [i for i in range(len(lines)) if i not in near]
    for i in order:
        line = lines[i]
        if branch is None and (m := _BRANCH.search(line)):
            branch = Found(m.group(1), line)
        if account is None:
            for m in _ACCOUNT.finditer(line):
                if _ACCOUNT_NOT.search(line[max(0, m.start() - 12): m.start() + 4]) and not re.search(r"bank", line, re.I):
                    continue
                digits = re.sub(r"\D", "", m.group(1))
                if 6 <= len(digits) <= 16 and digits not in exclude and (branch is None or digits != branch.value):
                    account = Found(digits, line)
                    break
    return bank, branch, account


def extract_fields(text: str, known_invoice_numbers: dict[str, str] | None = None) -> dict[str, dict[str, Any] | None]:
    """Extract invoice fields from document text.

    ``known_invoice_numbers`` (comparison key -> invoice number in the payment data) lets a document whose invoice
    number has no recognisable label still be matched, by scanning the text for a known number.

    Some invoices print the invoice number under an 'Account Number' label. A value under such a label is used as
    the invoice number when it is an invoice number in the payment data (and the labelled invoice number, if any,
    is not), or when the document has no other invoice number and the value is not the bank account.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    compact = re.sub(r"\s", "", text).upper()
    out: dict[str, Found | None] = {
        "invoice_number": _invoice_number(lines),
        "invoice_date": _invoice_date(lines),
        "vendor_name": _vendor(lines, compact),
        "amount": _amount(lines),
    }
    out["bank_name"], out["branch_code"], out["account_number"] = _bank(lines)

    known = known_invoice_numbers or {}
    accounts = _account_labelled(lines)

    def use_account(c: Found) -> None:
        out["invoice_number"] = c
        digits = re.sub(r"\D", "", str(c.value))
        if out["account_number"] and out["account_number"].value == digits:  # it was not a bank account after all
            out["bank_name"], out["branch_code"], out["account_number"] = _bank(lines, frozenset({digits}))

    if known and (out["invoice_number"] is None or _key(out["invoice_number"].value) not in known):
        for c in accounts:
            if _key(c.value) in known:
                use_account(Found(known[_key(c.value)], c.evidence, c.method))
                break

    if out["invoice_number"] is None and known_invoice_numbers:
        upper = text.upper()
        # Longest numbers first so 'INV-0012' wins over 'INV-001'. Separators inside the number may differ
        # ('PN-100777' vs 'PN100777'); digits must not continue on either side.
        for key, original in sorted(known_invoice_numbers.items(), key=lambda kv: -len(kv[0])):
            if len(key) < 5:
                continue
            pattern = r"[\s\-/_.]?".join(map(re.escape, key))
            m = re.search(rf"(?<![0-9]){pattern}(?![0-9])", upper)
            if m:
                line = next((ln for ln in lines if m.group(0) in ln.upper()), "")
                out["invoice_number"] = Found(original, line, "document scan")
                break

    if out["invoice_number"] is None and accounts:
        # No invoice number anywhere: the account number stands in for it, so it is still checked against the data.
        # The bank account itself is only used when nothing else on the document says it is a bank account.
        bank_acct = out["account_number"].value if out["account_number"] else None
        has_bank_context = bool(out["bank_name"] or out["branch_code"])
        # A meter account number is the usual stand-in, so it is preferred over any other account number.
        for c in sorted(accounts, key=lambda c: not re.search(r"meter", c.evidence, re.I)):
            if re.sub(r"\D", "", str(c.value)) != bank_acct or not has_bank_context:
                use_account(c)
                break
    return {k: (v.to_dict() if v else None) for k, v in out.items()}
