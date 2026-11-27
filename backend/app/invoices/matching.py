"""Check extracted invoice fields against the payment line items recorded for the same invoice number.

Checks per invoice
------------------
* Invoice number – is it in the payment data at all?
* Vendor name    – fuzzy comparison (legal suffixes such as '(Pty) Ltd' and punctuation are ignored).
* Amount         – invoice total vs the payment amount column in the data. It agrees (OK) when the total equals the
                   payment amount of the invoice's line, or the sum of the payment amounts when the invoice is paid
                   over several lines. Otherwise over/under payment is flagged, and the same total paid on two or more
                   lines is flagged as a possible duplicate payment.
* Bank details   – account number, branch code and bank name vs the vendor's bank details in the data
                   (a different account is a classic payment-redirection red flag).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from functools import cached_property
from typing import Any

from app.core.text import cell_text
from app.invoices.fields import bank_key
from app.ingest.readers import Table
from app.services.gis import _amount, _display

# Status of the whole invoice
MATCHED, EXCEPTION, REVIEW, NOT_FOUND, UNREADABLE = "matched", "exception", "review", "not_found", "unreadable"
# Status of one check
OK, MISMATCH, MISSING, UNAVAILABLE = "match", "mismatch", "missing", "unavailable"

AMOUNT_TOLERANCE = 1.00  # rand; differences up to this (or 0.1 %) are rounding
VENDOR_MATCH, VENDOR_SIMILAR = 0.85, 0.6

_LEGAL = {"PTY", "PROPRIETARY", "LTD", "LIMITED", "CC", "INC", "THE", "CO", "COMPANY", "TA", "T", "A", "AND", "SA", "RF", "NPC"}


def invoice_key(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", cell_text(value).upper())


def _digits(value: object) -> str:
    return re.sub(r"\D", "", cell_text(value))


def _vendor_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[A-Z0-9]+", (name or "").upper()) if t not in _LEGAL]


def vendor_similarity(a: str, b: str) -> float:
    ta, tb = _vendor_tokens(a), _vendor_tokens(b)
    if not ta or not tb:
        return 0.0
    ca, cb = "".join(ta), "".join(tb)
    if ca == cb:
        return 1.0
    # Numbers in a name identify the entity ('Vendor 1' is not 'Vendor 3'); OCR can't be trusted to drop them.
    na, nb = {t for t in ta if t.isdigit()}, {t for t in tb if t.isdigit()}
    if na and nb and na != nb:
        return round(min(0.5, SequenceMatcher(None, ca, cb).ratio()), 3)
    seq = SequenceMatcher(None, ca, cb).ratio()
    sa, sb = set(ta), set(tb)
    overlap = len(sa & sb) / min(len(sa), len(sb))  # 'ACME TOWERS' vs 'ACME TOWERS SOUTH' -> 1.0
    return round(max(seq, 0.95 * overlap if overlap == 1 else seq), 3)


# ------------------------------------------------------------------------------------------------ the ledger
# ------------------------------------------------------------------------------- vendor names known from the data
# Words that may sit between the words of a name on the document but are dropped from the compared name.
_FILLER = r"(?:AND|THE|OF|TA|PTY|PROPRIETARY|CO|COMPANY)?"
_MIN_NAME = 5  # shorter compact names ('TO', 'ABC') would be found in almost any document
FROM_DATA = "matched to payment data"


def _compact(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _name_pattern(name: str) -> re.Pattern[str] | None:
    """Regex finding ``name`` in compacted text: spacing, punctuation and legal suffixes do not matter."""
    tokens = _vendor_tokens(name)
    if len("".join(tokens)) < _MIN_NAME:
        return None
    return re.compile(r"(?<![0-9])" * tokens[0][0].isdigit() + _FILLER.join(map(re.escape, tokens))
                      + r"(?![0-9])" * tokens[-1][-1].isdigit())


def _fuzzy_line(name: str, lines: list[str]) -> str | None:
    """The line holding a slightly misread (OCR) spelling of ``name``, if any."""
    target = "".join(_vendor_tokens(name))
    n = len(target)
    if n < 8:
        return None
    digits = re.findall(r"\d+", target)
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(target)
    for line in lines:
        c = _compact(line)
        for start in range(0, max(1, len(c) - n + 1)):
            window = c[start:start + n]
            if len(window) < 0.85 * n:
                break
            if (target[-1].isdigit() and c[start + n:start + n + 1].isdigit()) or (
                    target[0].isdigit() and start and c[start - 1].isdigit()):
                continue  # 'Vendor 1' is not the start of 'Vendor 12'
            sm.set_seq1(window)
            # Numbers in a name identify the entity, so they must agree; a name without numbers may still be
            # read with a stray digit ('B0DY CORPORATE').
            if sm.quick_ratio() >= 0.88 and sm.ratio() >= 0.88 and (not digits or re.findall(r"\d+", window) == digits):
                return line
    return None


def find_vendor(text: str, ledger: "Ledger", invoice_number: object) -> dict[str, Any] | None:
    """Vendor of the invoice, recognised by looking for the vendor names of the payment data in the document.

    The vendor(s) the data records for this invoice number are looked for first (exact, then allowing OCR
    misreads), then every other vendor in the data, longest name first. Returns an extracted-field dict or None.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    compact = _compact(text)

    def evidence(name: str, m: re.Match[str]) -> str:
        hit, first = m.group(0), _vendor_tokens(name)[0]
        return next((ln for ln in lines if hit in _compact(ln)), None) or next(
            (ln for ln in lines if first in _compact(ln)), "")

    def exact(name: str) -> dict[str, Any] | None:
        p = _name_pattern(name)
        m = p.search(compact) if p else None
        return {"value": name, "evidence": evidence(name, m), "method": FROM_DATA} if m else None

    own = list(dict.fromkeys(ln.vendor_name for ln in ledger.rows.get(invoice_key(invoice_number), []) if ln.vendor_name))
    for name in own:
        if found := exact(name):
            return found
    for name in own:
        if line := _fuzzy_line(name, lines):
            return {"value": name, "evidence": line, "method": FROM_DATA}
    for name in ledger.vendor_names:
        if name not in own and _vendor_tokens(name)[0] in compact and (found := exact(name)):
            return found
    return None


@dataclass
class LedgerRow:
    invoice_number: str
    vendor_name: str
    amount: float | None
    amount_text: str
    payment_date: str
    site_id: str
    tnumber: str
    vendor_site_code: str
    bank_name: str
    branch_code: str
    account_number: str
    row: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Ledger:
    source: str  # description shown to the user
    rows: dict[str, list[LedgerRow]]  # invoice key -> line items
    has_bank: bool
    row_count: int

    @property
    def known_numbers(self) -> dict[str, str]:
        return {k: v[0].invoice_number for k, v in self.rows.items()}

    @cached_property
    def vendor_names(self) -> list[str]:
        """Distinct vendor names in the data, longest first ('Acme Towers South' is tried before 'Acme Towers')."""
        names = {ln.vendor_name for rows in self.rows.values() for ln in rows if _vendor_tokens(ln.vendor_name)}
        return sorted(names, key=lambda n: (-len(n), n))


def ledger_from_payments(payments: list[dict[str, Any]], source: str, bank_for) -> Ledger:
    """Ledger from the master database of a derivation run (``GisData.all_payments``).

    ``bank_for(vendor, vendor_site_code)`` returns the vendor's bank details as written to the master workbook.
    """
    rows: dict[str, list[LedgerRow]] = {}
    for p in payments:
        key = invoice_key(p.get("invoice_number"))
        if not key:
            continue
        bank = bank_for(p.get("vendor_name") or "", p.get("vendor_site_code") or "")
        rows.setdefault(key, []).append(LedgerRow(
            invoice_number=p["invoice_number"], vendor_name=p.get("vendor_name") or "", amount=p.get("_amount"),
            amount_text=p.get("payment_amount") or "", payment_date=p.get("payment_date") or "",
            site_id=p.get("site_id") or "", tnumber=p.get("tnumber") or "", vendor_site_code=p.get("vendor_site_code") or "",
            bank_name=bank.get("Bank Name", ""), branch_code=str(bank.get("Bank Num", "")),
            account_number=str(bank.get("Bank Account Num", "")), row=p.get("row") or 0,
        ))
    return Ledger(source, rows, has_bank=True, row_count=len(payments))


def ledger_from_table(t: Table) -> Ledger:
    """Ledger from an uploaded payment file (any worksheet with an invoice-number column)."""
    col = t.columns.get
    amount_col = col("PAYMENT_AMOUNT", col("INVOICE_AMOUNT"))
    code_col = col("VENDOR_SITE_CODE", col("VENDOR_SITE"))

    def val(i: int, pos: int | None) -> str:
        return _display(t.df.iat[i, pos]) if pos is not None else ""

    rows: dict[str, list[LedgerRow]] = {}
    for i in range(t.row_count):
        number = val(i, col("INVOICE_NUMBER"))
        key = invoice_key(number)
        if not key:
            continue
        amount_text = val(i, amount_col)
        rows.setdefault(key, []).append(LedgerRow(
            invoice_number=number, vendor_name=val(i, col("VENDOR_NAME")), amount=_amount(amount_text),
            amount_text=amount_text, payment_date=val(i, col("PAYMENT_DATE")), site_id=val(i, col("SITE_ID")),
            tnumber=val(i, col("T_NUMBER")), vendor_site_code=val(i, code_col), bank_name=val(i, col("BANK_NAME")),
            branch_code=val(i, col("BANK_BRANCH")), account_number=val(i, col("BANK_ACCOUNT")), row=t.row_numbers[i],
        ))
    has_bank = col("BANK_ACCOUNT") is not None
    return Ledger(f"{t.file_name} [{t.sheet_name}]", rows, has_bank=has_bank, row_count=t.row_count)


# ---------------------------------------------------------------------------------------------- validation
def _money(v: float | None) -> str:
    return "—" if v is None else f"R {v:,.2f}"


def _check(field: str, label: str, invoice: Any, data: Any, status: str, note: str = "") -> dict[str, Any]:
    return {"field": field, "label": label, "invoice": invoice, "data": data, "status": status, "note": note}


def _value(fields: dict[str, Any], name: str) -> Any:
    return (fields.get(name) or {}).get("value")


def validate_invoice(fields: dict[str, Any], ledger: Ledger) -> dict[str, Any]:
    """Compare one invoice's extracted fields with its line items. Returns status, checks, flags and line items."""
    number, vendor, amount = _value(fields, "invoice_number"), _value(fields, "vendor_name"), _value(fields, "amount")
    checks: list[dict[str, Any]] = []
    flags: list[str] = []
    out = {"status": None, "checks": checks, "flags": flags, "line_items": [], "data_amount": None, "difference": None,
           "value_at_risk": 0.0}

    if not number:
        out["status"] = REVIEW
        checks.append(_check("invoice_number", "Invoice number", None, None, MISSING, "Not found on the document"))
        flags.append("Invoice number could not be read from the document; match it manually.")
        return out

    lines = ledger.rows.get(invoice_key(number), [])
    out["line_items"] = [ln.to_dict() for ln in lines]
    if not lines:
        out["status"] = NOT_FOUND
        checks.append(_check("invoice_number", "Invoice number", number, None, MISMATCH, "Not in the payment data"))
        flags.append("Invoice number is not in the payment data: unrecorded, unpaid or mis-keyed invoice.")
        return out
    checks.append(_check("invoice_number", "Invoice number", number, lines[0].invoice_number, OK,
                         f"{len(lines)} line item{'s' if len(lines) != 1 else ''} in the data"))

    # Vendor
    data_vendors = [v for v, _ in Counter(ln.vendor_name for ln in lines if ln.vendor_name).most_common()]
    data_vendor = data_vendors[0] if data_vendors else None
    if not data_vendor:
        checks.append(_check("vendor_name", "Vendor name", vendor, None, UNAVAILABLE, "No vendor name in the data"))
    elif not vendor:
        checks.append(_check("vendor_name", "Vendor name", None, data_vendor, MISSING, "Not found on the document"))
    else:
        score = max(vendor_similarity(vendor, v) for v in data_vendors)
        if score >= VENDOR_MATCH:
            checks.append(_check("vendor_name", "Vendor name", vendor, data_vendor, OK, f"{score:.0%} similar" if score < 1 else ""))
        else:
            checks.append(_check("vendor_name", "Vendor name", vendor, data_vendor, MISMATCH,
                                 f"Only {score:.0%} similar" if score >= VENDOR_SIMILAR else "Different vendor"))
            flags.append(f"Vendor on the invoice ('{vendor}') differs from the vendor paid in the data ('{data_vendor}').")
    if len(data_vendors) > 1:
        flags.append(f"The data lists this invoice number under {len(data_vendors)} vendors: {', '.join(data_vendors)}.")

    # Amount
    amounts = [ln.amount for ln in lines if ln.amount is not None]
    paid = round(sum(amounts), 2) if amounts else None
    out["data_amount"] = paid
    if paid is None:
        checks.append(_check("amount", "Amount", amount, None, UNAVAILABLE, "No payment amount in the data"))
    elif amount is None:
        checks.append(_check("amount", "Amount", None, paid, MISSING, "Total not found on the document"))
    else:
        diff = round(paid - amount, 2)
        out["difference"] = diff
        tolerance = max(AMOUNT_TOLERANCE, abs(amount) * 0.001)
        same = [ln for ln in lines if ln.amount is not None and abs(ln.amount - amount) <= tolerance]
        repeats = len(same)
        if abs(diff) <= tolerance:
            note = "" if len(amounts) == 1 else f"Sum of {len(amounts)} payment amounts"
            checks.append(_check("amount", "Amount", amount, paid, OK, note))
        elif repeats == 1:
            # The invoice total equals the payment amount on one line of the data: the invoice was paid as invoiced.
            # Other lines under the same invoice number (other sites or charges) are listed but don't make it a mismatch.
            hit = same[0]
            out["data_amount"], out["difference"] = hit.amount, round(hit.amount - amount, 2)
            others = len(amounts) - 1
            note = f"Matches the payment amount{f' (row {hit.row})' if hit.row else ''}"
            if others:
                note += f"; {others} other line{'s' if others != 1 else ''} under this invoice number"
            checks.append(_check("amount", "Amount", amount, hit.amount, OK, note))
        else:
            note = f"Paid {_money(abs(diff))} {'more' if diff > 0 else 'less'} than invoiced"
            checks.append(_check("amount", "Amount", amount, paid, MISMATCH, note))
            if repeats >= 2:
                flags.append(f"Invoice appears to be paid {repeats} times (possible duplicate payment): {_money(diff)} overpaid.")
            elif diff > 0:
                flags.append(f"Overpayment: {_money(paid)} paid against an invoice total of {_money(amount)} ({_money(diff)} over).")
            else:
                flags.append(f"Underpayment: {_money(paid)} paid against an invoice total of {_money(amount)} ({_money(-diff)} short).")
            if diff > 0:
                out["value_at_risk"] = diff

    # Bank details
    inv_acct, inv_branch = _digits(_value(fields, "account_number")), _digits(_value(fields, "branch_code"))
    inv_bank = bank_key(_value(fields, "bank_name"))
    ref = next((ln for ln in lines if ln.account_number), None)
    shown_inv = " · ".join(x for x in (inv_bank, inv_branch, inv_acct) if x) or None
    if not ledger.has_bank or ref is None:
        checks.append(_check("bank", "Bank details", shown_inv, None, UNAVAILABLE, "No bank details in the data"))
    elif not (inv_acct or inv_branch or inv_bank):
        checks.append(_check("bank", "Bank details", None, " · ".join((ref.bank_name, ref.branch_code, ref.account_number)),
                             MISSING, "Not found on the document"))
    else:
        problems = []
        if inv_acct and inv_acct != _digits(ref.account_number):
            problems.append("account number")
        if inv_branch and _digits(ref.branch_code) and inv_branch != _digits(ref.branch_code):
            problems.append("branch code")
        if inv_bank and bank_key(ref.bank_name) and inv_bank != bank_key(ref.bank_name):
            problems.append("bank")
        data_shown = " · ".join(x for x in (ref.bank_name, ref.branch_code, ref.account_number) if x)
        if problems:
            checks.append(_check("bank", "Bank details", shown_inv, data_shown, MISMATCH, "Different " + ", ".join(problems)))
            flags.append("Bank details on the invoice differ from the vendor's bank details in the data "
                         f"({', '.join(problems)}): verify with the vendor before paying (possible payment redirection).")
        else:
            checks.append(_check("bank", "Bank details", shown_inv, data_shown, OK,
                                 "" if inv_acct else "Account number not on the document; bank/branch agree"))

    statuses = {c["status"] for c in checks}
    out["status"] = EXCEPTION if MISMATCH in statuses else REVIEW if MISSING in statuses else MATCHED
    return out


def summarise(results: list[dict[str, Any]], ledger: Ledger) -> dict[str, Any]:
    counts = Counter(r["status"] for r in results)
    by_check = Counter(c["field"] for r in results for c in r["checks"] if c["status"] == MISMATCH and c["field"] != "invoice_number")
    invoice_total = sum((_value(r["extracted"], "amount") or 0) for r in results)
    return {
        "invoices": len(results),
        "matched": counts[MATCHED],
        "exceptions": counts[EXCEPTION],
        "review": counts[REVIEW],
        "not_found": counts[NOT_FOUND],
        "unreadable": counts[UNREADABLE],
        "mismatches_by_check": {"vendor_name": by_check["vendor_name"], "amount": by_check["amount"], "bank": by_check["bank"]},
        "invoice_total": round(invoice_total, 2),
        "value_at_risk": round(sum(r["value_at_risk"] for r in results), 2),
        "data_source": ledger.source,
        "data_rows": ledger.row_count,
        "data_invoices": len(ledger.rows),
        "data_has_bank_details": ledger.has_bank,
    }


def flag_duplicate_uploads(results: list[dict[str, Any]]) -> None:
    """The same invoice number in several uploaded documents is flagged on each of them."""
    seen: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        key = invoice_key(_value(r["extracted"], "invoice_number"))
        if key:
            seen.setdefault(key, []).append(r)
    for group in seen.values():
        if len(group) < 2:
            continue
        for r in group:
            others = ", ".join(o["file"] for o in group if o is not r)
            r["flags"].append(f"The same invoice number is in another uploaded document ({others}): possible duplicate submission.")
            if r["status"] in (MATCHED, REVIEW):
                r["status"] = EXCEPTION
