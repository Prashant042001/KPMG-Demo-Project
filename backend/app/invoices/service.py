"""Invoice validation run: read every uploaded invoice, extract its fields, check them and build the report."""
from __future__ import annotations

import io
import logging
import time
from typing import Any, Callable

from openpyxl import Workbook

from app.core.errors import FileValidationError
from app.ingest.readers import UploadedFile
from app.invoices.extract import read_document
from app.invoices.fields import extract_fields
from app.invoices.matching import (
    UNREADABLE, Ledger, find_vendor, flag_duplicate_uploads, summarise, validate_invoice,
)
from app.output.writer import _Sanitiser, _sheet  # same sheet styling as the master workbook

log = logging.getLogger(__name__)

STATUS_LABELS = {"matched": "Matched", "exception": "Exception", "review": "Needs review", "not_found": "Not in data",
                 "unreadable": "Not readable"}


def _one(f: UploadedFile, ledger: Ledger) -> dict[str, Any]:
    base = {"file": f.name, "size_bytes": f.size, "pages": 0, "method": "not read", "ocr_confidence": None, "warnings": []}
    try:
        doc = read_document(f)
    except FileValidationError as exc:
        return {**base, "status": UNREADABLE, "extracted": {}, "checks": [], "flags": [exc.message], "line_items": [],
                "data_amount": None, "difference": None, "value_at_risk": 0.0}
    base.update(pages=doc.pages, method=doc.method, ocr_confidence=doc.ocr_confidence, warnings=doc.warnings)
    if not doc.text.strip():
        return {**base, "status": UNREADABLE, "extracted": {}, "checks": [], "line_items": [], "data_amount": None,
                "difference": None, "value_at_risk": 0.0, "flags": ["No text could be read from the document."]}
    fields = extract_fields(doc.text, ledger.known_numbers)
    # A vendor name from the payment data that is printed on the document beats the label/layout guess.
    if vendor := find_vendor(doc.text, ledger, (fields.get("invoice_number") or {}).get("value")):
        fields["vendor_name"] = vendor
    return {**base, "extracted": fields, **validate_invoice(fields, ledger)}


def run_invoice_validation(
    files: list[UploadedFile], ledger: Ledger, progress: Callable[[int, int], None] = lambda done, total: None
) -> dict[str, Any]:
    started = time.time()
    results = []
    for i, f in enumerate(files):
        progress(i, len(files))
        results.append(_one(f, ledger))
    flag_duplicate_uploads(results)
    for i, r in enumerate(results):
        r["id"] = i
    summary = summarise(results, ledger)
    log.info("Validated %d invoice(s) in %.1fs: %s", len(files), time.time() - started,
             {k: summary[k] for k in ("matched", "exceptions", "review", "not_found", "unreadable")})
    return {"summary": summary, "results": results}


# ------------------------------------------------------------------------------------------------- report
def _v(r: dict[str, Any], name: str) -> Any:
    return (r["extracted"].get(name) or {}).get("value")


def _check(r: dict[str, Any], field: str) -> dict[str, Any]:
    return next((c for c in r["checks"] if c["field"] == field), {})


RESULT_HEADERS = ["File", "Status", "Invoice Number", "Invoice Date", "Vendor (invoice)", "Vendor (data)", "Vendor check",
                  "Amount (invoice)", "Payment amount (data)", "Difference", "Amount check", "Bank details (invoice)",
                  "Bank details (data)", "Bank check", "Line items", "Value at risk", "Flags", "Read with", "Pages"]
RESULT_WIDTHS = [30, 14, 18, 13, 30, 30, 13, 16, 18, 14, 13, 36, 36, 13, 10, 14, 90, 20, 8]
LINE_HEADERS = ["File", "Invoice Number", "Source row", "Vendor Name", "Payment Date", "Payment Amount", "SITE ID", "TNUMBER",
                "Vendor Site Code", "Bank Name", "Bank Num", "Bank Account Num"]
LINE_WIDTHS = [30, 18, 11, 30, 14, 16, 10, 12, 20, 20, 12, 18]


def build_report(run: dict[str, Any]) -> bytes:
    """Excel report: summary, one row per invoice, and the matched line items."""
    san = _Sanitiser()
    wb = Workbook(write_only=True)
    s = run["summary"]
    ws = _sheet(wb, "Summary", ["Item", "Value"], [36, 60])
    for k, v in [("Invoices validated", s["invoices"]), ("Matched", s["matched"]), ("Exceptions", s["exceptions"]),
                 ("Needs review", s["review"]), ("Not in payment data", s["not_found"]), ("Not readable", s["unreadable"]),
                 ("Vendor mismatches", s["mismatches_by_check"]["vendor_name"]),
                 ("Amount mismatches", s["mismatches_by_check"]["amount"]),
                 ("Bank detail mismatches", s["mismatches_by_check"]["bank"]),
                 ("Total of invoices read (R)", s["invoice_total"]), ("Value at risk - overpaid (R)", s["value_at_risk"]),
                 ("Payment data", s["data_source"]), ("Payment data rows", s["data_rows"])]:
        ws.append([san.xlsx(ws, k), san.xlsx(ws, v)])

    ws = _sheet(wb, "Invoice Results", RESULT_HEADERS, RESULT_WIDTHS)
    for r in run["results"]:
        vc, ac, bc = _check(r, "vendor_name"), _check(r, "amount"), _check(r, "bank")
        row = [r["file"], STATUS_LABELS[r["status"]], _v(r, "invoice_number"), _v(r, "invoice_date"), _v(r, "vendor_name"),
               vc.get("data"), vc.get("status"), _v(r, "amount"), r["data_amount"], r["difference"], ac.get("status"),
               bc.get("invoice"), bc.get("data"), bc.get("status"), len(r["line_items"]), r["value_at_risk"] or None,
               " | ".join(r["flags"]), r["method"], r["pages"]]
        ws.append([san.xlsx(ws, v) for v in row])

    ws = _sheet(wb, "Line Items", LINE_HEADERS, LINE_WIDTHS)
    for r in run["results"]:
        for ln in r["line_items"]:
            row = [r["file"], ln["invoice_number"], ln["row"], ln["vendor_name"], ln["payment_date"], ln["amount"],
                   ln["site_id"], ln["tnumber"], ln["vendor_site_code"], ln["bank_name"], ln["branch_code"], ln["account_number"]]
            ws.append([san.xlsx(ws, v) for v in row])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
