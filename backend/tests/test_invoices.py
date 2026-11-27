"""Invoice validation: text extraction, field parsing, matching against payment data, and the API."""
from __future__ import annotations

import io
import time

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.ingest.readers import UploadedFile
from app.invoices.extract import read_document
from app.invoices.fields import extract_fields, parse_date, parse_money
from app.invoices.matching import (
    EXCEPTION, MATCHED, MISMATCH, NOT_FOUND, OK, REVIEW, Ledger, LedgerRow, flag_duplicate_uploads, validate_invoice,
    vendor_similarity,
)
from app.main import app
from app.output.master_layout import vendor_values
from samples import invoices as demo
from samples import synthetic as syn

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"


def _values(fields):
    return {k: (v or {}).get("value") for k, v in fields.items()}


# ------------------------------------------------------------------------------------------------ parsing
@pytest.mark.parametrize("text, expected", [
    ("R 12,345.67", 12345.67), ("12 345,67", 12345.67), ("1.234.567,00", 1234567.0), ("(1 000.00)", -1000.0),
    ("1,020", 1020.0), ("1020.5", 1020.5), ("abc", None),
])
def test_parse_money(text, expected):
    assert parse_money(text) == expected


@pytest.mark.parametrize("text, iso", [("15 March 2025", "2025-03-15"), ("2025/03/15", "2025-03-15"), ("15/03/2025", "2025-03-15"),
                                       ("15-Mar-2025", "2025-03-15"), ("15March2025", "2025-03-15")])
def test_parse_date(text, iso):
    assert parse_date(text) == iso


def test_fields_from_ocr_text_without_spaces():
    text = """AcmeTowers(Pty)Ltd  TAXINVOICE
InvoiceNo:PN-100234  InvoiceDate:02/04/2025
Bill To:
SyntheticNetworkOperator
Sub Total:R 10,735.37
VAT@15%:R1,610.30
TotalDue:R12,345.67
Bank:StandardBank  BranchCode:051001
AccountNumber:1234567890"""
    v = _values(extract_fields(text))
    assert v == {"invoice_number": "PN-100234", "invoice_date": "2025-04-02", "vendor_name": "AcmeTowers(Pty)Ltd",
                 "amount": 12345.67, "bank_name": "Standard Bank", "branch_code": "051001", "account_number": "1234567890"}


def test_fields_with_values_on_the_next_line_and_labelled_vendor():
    text = """Statement and Tax Invoice
Supplier: Rooftop Leasing CC
Customer Account No: 5544
Invoice Number
EL/2025/0042
Amount Due
R 3 450,00
Pay to Nedbank, account 1122334455"""
    v = _values(extract_fields(text))
    assert v["invoice_number"] == "EL/2025/0042"
    assert v["vendor_name"] == "Rooftop Leasing CC"
    assert v["amount"] == 3450.0
    assert v["bank_name"] == "Nedbank" and v["account_number"] == "1122334455"  # not the customer account


def test_subtotal_and_vat_are_not_the_total():
    v = _values(extract_fields("Subtotal 900.00\nVAT 15% 135.00\nTotal 1 035.00"))
    assert v["amount"] == 1035.0


def test_unlabelled_invoice_number_found_from_known_numbers():
    v = _values(extract_fields("Remittance for PN100777 thank you", {"PN100777": "PN-100777", "PN100": "PN-100"}))
    assert v["invoice_number"] == "PN-100777"


def test_account_number_label_is_read_as_the_invoice_number():
    known = {"PN100777": "PN-100777", "7700451234": "7700451234"}
    # No invoice-number label: the account number is the invoice number, the bank account stays the bank account.
    text = "Acme Towers (Pty) Ltd\nAccount Number: PN-100777\nTotal Due: R 1 000.00\nBank: Nedbank\nAccount No: 1122334455"
    f = extract_fields(text, known)
    assert f["invoice_number"]["value"] == "PN-100777" and f["invoice_number"]["method"] == "account number label"
    assert f["account_number"]["value"] == "1122334455"

    # All-digit value that would otherwise be taken for the bank account; OCR without spaces, value on the next line.
    v = _values(extract_fields("AccountNumber\n7700 4512 34\nTotalDue:R500.00", known))
    assert v["invoice_number"] == "7700451234" and v["account_number"] is None

    # A labelled invoice number that is not in the data gives way to an account number that is.
    v = _values(extract_fields("Invoice No: REF-1\nCustomer Account No: PN100777", known))
    assert v["invoice_number"] == "PN-100777"

    # A labelled invoice number that is in the data is kept.
    v = _values(extract_fields("Invoice No: PN-100777\nAccount Number: 7700451234", known))
    assert v["invoice_number"] == "PN-100777" and v["account_number"] == "7700451234"

    # Not in the data and no invoice label: still used, so validation reports it as not in the payment data.
    v = _values(extract_fields("Account Number: ZX-555\nTotal 100.00", known))
    assert v["invoice_number"] == "ZX-555"
    res = validate_invoice(extract_fields("Account Number: ZX-555\nTotal 100.00", known), _ledger(_row()))
    assert res["status"] == NOT_FOUND

    # Only a bank account, clearly bank details: not mistaken for an invoice number.
    v = _values(extract_fields("Bank: Nedbank\nBranch Code: 198765\nAccount Number: 1122334455", known))
    assert v["invoice_number"] is None and v["account_number"] == "1122334455"


@pytest.mark.parametrize("text", [
    "Supplier: Synthetic Vendor 2\nMeter Account Number: 7700451234\nTotal Due: R 1 000.00\nAccount Number: 1234567890",
    "Supplier: Synthetic Vendor 2\nAccount Number: 1234567890\nTotal Due: R 1 000.00\nMeter Account Number: 7700451234",
    "Supplier:SyntheticVendor2\nAccountNumber:1234567890\nTotalDue:R1,000.00\nMeterAccountNo\n7700 4512 34",
])
def test_two_account_numbers_the_one_in_the_data_is_the_invoice_number(text):
    # A bank account and a meter account number, in either order: whichever is in the payment data is the invoice
    # number, the other one is the bank account, and the invoice is validated against that data.
    ledger = _ledger(_row(number="7700451234", vendor="Synthetic Vendor 2"))
    fields = extract_fields(text, ledger.known_numbers)
    v = _values(fields)
    assert v["invoice_number"] == "7700451234" and v["account_number"] == "1234567890"
    res = validate_invoice(fields, ledger)
    assert res["status"] == MATCHED and len(res["line_items"]) == 1 and _status(res, "bank") == OK


def test_two_account_numbers_neither_in_the_data_uses_the_meter_account():
    text = "Account Number: 1234567890\nMeter Account Number: 7700451234\nTotal Due: R 1 000.00"
    v = _values(extract_fields(text, {"INV1": "INV-1"}))
    assert v["invoice_number"] == "7700451234" and v["account_number"] == "1234567890"


def test_vendor_is_recognised_from_the_vendor_names_in_the_data():
    from app.invoices.matching import FROM_DATA, find_vendor

    ledger = _ledger(_row(number="INV-1", vendor="BODY CORPORATE OF CONSTANTIA PARK"),
                     _row(number="INV-2", vendor="CAPE TOWN CHAMBER OF COMMERCE & INDUSTRY"),
                     _row(number="INV-3", vendor="PEC METERING CC"),
                     _row(number="INV-4", vendor="Synthetic Vendor 1"),
                     _row(number="INV-5", vendor="TO"))

    # The label guess reads junk ('TO'); the vendor of the data is printed elsewhere on the document.
    text = "TAX INVOICE\nFrom: TO\nThe Body Corporate of\nConstantia Park\nInvoice No: INV-1\nTotal Due: R 6,848.51"
    assert _values(extract_fields(text))["vendor_name"] is None  # 'TO' is no longer accepted as a name
    v = find_vendor(text, ledger, "INV-1")
    assert v["value"] == "BODY CORPORATE OF CONSTANTIA PARK" and v["method"] == FROM_DATA

    # OCR without spaces, '&' printed as 'and'.
    v = find_vendor("Subtotalbeforetaxes 2,106.12\nCapeTownChamberofCommerceandIndustry\nInvoice: INV-2", ledger, "INV-2")
    assert v["value"] == "CAPE TOWN CHAMBER OF COMMERCE & INDUSTRY" and "CapeTown" in v["evidence"]

    # The customer is printed prominently; the vendor paid in the data is in the small print.
    text = "MTN Group Limited\nInvoice No: INV-3\nTotal 30,823.12\nPayable to PEC Metering cc, Reg 1999/000001/23"
    assert find_vendor(text, ledger, "INV-3")["value"] == "PEC METERING CC"

    # OCR misread of a letter is tolerated for the invoice's own vendor.
    assert find_vendor("B0DY CORPORATE OF CONSTANTlA PARK", ledger, "INV-1")["value"] == "BODY CORPORATE OF CONSTANTIA PARK"

    # A different vendor of the data on the document is still reported (a real mismatch), numbers are respected,
    # and very short names are never searched for.
    assert find_vendor("Remit to PEC Metering CC", ledger, "INV-4")["value"] == "PEC METERING CC"
    assert find_vendor("Synthetic Vendor 12 (Pty) Ltd", ledger, "INV-4") is None
    assert find_vendor("Bill to: someone", ledger, "INV-5") is None


@pytest.mark.parametrize("a, b, same", [
    ("Synthetic Vendor 3 (Pty) Ltd", "Synthetic Vendor 3", True),
    ("SyntheticVendor 3(Pty)Ltd", "SYNTHETIC VENDOR 3", True),
    ("Acme Towers Pty Ltd", "ACME TOWERS (PTY) LIMITED", True),
    ("Synthetic Vendor 1", "Synthetic Vendor 3", False),
    ("Synthetic Holdings", "Synthetic Vendor 5", False),
])
def test_vendor_similarity(a, b, same):
    assert (vendor_similarity(a, b) >= 0.85) is same


# ------------------------------------------------------------------------------------------------ matching
def _row(number="INV-1", vendor="Acme Towers", amount=1000.0, account="1234567890", branch="051001", bank="Standard Bank", row=2):
    return LedgerRow(number, vendor, amount, f"{amount}", "2025-01-01", "6542", "T6542", "T6542", bank, branch, account, row)


def _ledger(*rows):
    out = {}
    for r in rows:
        out.setdefault(r.invoice_number.replace("-", ""), []).append(r)
    return Ledger("test", out, has_bank=True, row_count=len(rows))


def _fields(number="INV-1", vendor="Acme Towers (Pty) Ltd", amount=1000.0, account="1234567890", branch="051001", bank="Standard Bank"):
    vals = {"invoice_number": number, "vendor_name": vendor, "amount": amount, "account_number": account,
            "branch_code": branch, "bank_name": bank, "invoice_date": None}
    return {k: ({"value": v, "evidence": "", "method": "label"} if v is not None else None) for k, v in vals.items()}


def _status(res, field):
    return next(c["status"] for c in res["checks"] if c["field"] == field)


def test_all_checks_match():
    res = validate_invoice(_fields(), _ledger(_row()))
    assert res["status"] == MATCHED and all(c["status"] == OK for c in res["checks"]) and not res["flags"]


def test_rounding_difference_is_tolerated():
    assert validate_invoice(_fields(amount=1000.40), _ledger(_row()))["status"] == MATCHED


def test_overpayment_is_an_exception_with_value_at_risk():
    res = validate_invoice(_fields(amount=900.0), _ledger(_row()))
    assert res["status"] == EXCEPTION and _status(res, "amount") == MISMATCH
    assert res["difference"] == 100.0 and res["value_at_risk"] == 100.0 and "Overpayment" in res["flags"][0]


def test_invoice_paid_twice_is_flagged_as_duplicate_payment():
    res = validate_invoice(_fields(), _ledger(_row(row=2), _row(row=9)))
    assert res["status"] == EXCEPTION and res["value_at_risk"] == 1000.0
    assert "paid 2 times" in " ".join(res["flags"]) and len(res["line_items"]) == 2


def test_split_line_items_summing_to_the_invoice_match():
    res = validate_invoice(_fields(), _ledger(_row(amount=600.0, row=2), _row(amount=400.0, row=3)))
    assert res["status"] == MATCHED and res["data_amount"] == 1000.0


def test_invoice_total_equal_to_one_lines_payment_amount_is_ok():
    # The invoice number also appears on another line (e.g. another site); the payment amount on one line equals
    # the invoice total, so the invoice was paid as invoiced.
    res = validate_invoice(_fields(), _ledger(_row(amount=1000.0, row=4), _row(amount=250.0, row=5)))
    amount = next(c for c in res["checks"] if c["field"] == "amount")
    assert res["status"] == MATCHED and amount["status"] == OK and amount["data"] == 1000.0
    assert res["data_amount"] == 1000.0 and res["difference"] == 0.0 and res["value_at_risk"] == 0.0
    assert "row 4" in amount["note"] and "1 other line" in amount["note"] and not res["flags"]


def test_vendor_and_bank_mismatches():
    res = validate_invoice(_fields(vendor="Other Holdings", account="999999999"), _ledger(_row()))
    assert res["status"] == EXCEPTION
    assert _status(res, "vendor_name") == MISMATCH and _status(res, "bank") == MISMATCH
    assert any("payment redirection" in f for f in res["flags"])


def test_invoice_not_in_data():
    res = validate_invoice(_fields(number="INV-404"), _ledger(_row()))
    assert res["status"] == NOT_FOUND and res["line_items"] == []


def test_missing_fields_need_review():
    res = validate_invoice(_fields(vendor=None), _ledger(_row()))
    assert res["status"] == REVIEW
    assert validate_invoice(_fields(number=None), _ledger(_row()))["status"] == REVIEW


def test_same_invoice_uploaded_twice_is_flagged():
    ledger = _ledger(_row())
    results = [{"file": f, "extracted": _fields(), **validate_invoice(_fields(), ledger)} for f in ("a.pdf", "b.pdf")]
    flag_duplicate_uploads(results)
    assert all(r["status"] == EXCEPTION and "b.pdf" in " ".join(results[0]["flags"]) for r in results)


# ------------------------------------------------------------------------------------------------ documents
def test_read_pdf_text_layer():
    doc = read_document(UploadedFile("INV-0002.pdf", demo.demo_invoices()["INV-0002.pdf"], "invoice"))
    assert doc.method == "PDF text layer" and "INV-0002" in doc.text


def test_invalid_document_rejected():
    from app.core.errors import FileValidationError

    with pytest.raises(FileValidationError):
        read_document(UploadedFile("fake.pdf", b"not a pdf at all", "invoice"))
    with pytest.raises(FileValidationError):
        read_document(UploadedFile("notes.docx", b"PK\x03\x04", "invoice"))


def test_scanned_invoice_is_read_with_ocr():
    pytest.importorskip("rapidocr_onnxruntime")
    data = demo.scanned_png(demo.invoice_lines("INV-0006", "Synthetic Vendor 2", 1060.0, vendor_values("Synthetic Vendor 2")))
    doc = read_document(UploadedFile("INV-0006_scan.png", data, "invoice"))
    v = _values(extract_fields(doc.text))
    assert doc.method == "OCR" and v["invoice_number"] == "INV-0006" and v["amount"] == 1060.0
    assert v["account_number"] == vendor_values("Synthetic Vendor 2")["Bank Account Num"]


def test_multipage_black_and_white_tiff_is_read_page_by_page():
    pytest.importorskip("rapidocr_onnxruntime")
    data = demo.demo_invoices()["INV-0006_scan.tif"]
    assert data[:4] == b"II*\x00"
    doc = read_document(UploadedFile("INV-0006_scan.TIF", data, "invoice"))  # extension case does not matter
    v = _values(extract_fields(doc.text))
    assert doc.method == "OCR" and doc.pages == 2 and doc.ocr_pages == 2
    assert v["invoice_number"] == "INV-0006" and v["amount"] == 1060.0
    assert v["account_number"] == vendor_values("Synthetic Vendor 2")["Bank Account Num"]
    assert "Remittance" in doc.text  # the second page was read too


def test_scan_normalisation_handles_fax_resolution_and_bit_depth():
    from PIL import Image

    from app.invoices.extract import MIN_OCR_SIDE, _normalise_scan

    fax = Image.new("1", (1728, 1100), 1)  # fax 'normal' mode: 204 x 98 dpi, pixels twice as tall as wide
    fax.info["dpi"] = (204, 98)
    out = _normalise_scan(fax)
    assert out.mode == "RGB" and out.width == 1728 and abs(out.height - round(1100 * 204 / 98)) <= 1

    deep = Image.new("I;16", (2000, 2800), 40000)  # 16-bit greyscale scan
    assert _normalise_scan(deep).mode == "RGB"

    small = Image.new("L", (500, 700), 255)  # low-resolution scan is enlarged for OCR
    assert max(_normalise_scan(small).size) >= min(MIN_OCR_SIDE, 700 * 3)

    rgba = Image.new("RGBA", (1700, 2200), (0, 0, 0, 0))  # transparent background reads as white paper
    assert _normalise_scan(rgba).getpixel((5, 5)) == (255, 255, 255)


def test_bigtiff_signature_is_accepted_and_corrupt_tiff_rejected_cleanly():
    from app.core.errors import FileValidationError

    with pytest.raises(FileValidationError, match="could not be read as an image"):
        read_document(UploadedFile("broken.tif", b"II*\x00" + b"\x00" * 64, "invoice"))
    with pytest.raises(FileValidationError, match="does not look like a valid"):
        read_document(UploadedFile("fake.tiff", b"%PDF-1.4 not a tiff", "invoice"))


# ------------------------------------------------------------------------------------------------ API
@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/jobs/{job_id}").json()
        if body["status"] in ("completed", "failed"):
            return body
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def _derivation_job(client) -> str:
    files = [("source_file", ("src.xlsx", syn.base_workbook(), XLSX)),
             ("supporting_files", ("b.xlsx", syn.bts_workbook(), XLSX)),
             ("supporting_files", ("o.xlsx", syn.ops_workbook(), XLSX))]
    job_id = client.post("/api/process", files=files).json()["job_id"]
    assert _wait(client, job_id)["status"] == "completed"
    return job_id


def _pdf_uploads():
    return [("invoices", (n, b, PDF)) for n, b in demo.demo_invoices().items() if n.endswith(".pdf")]


def test_validate_against_master_database(client):
    job_id = _derivation_job(client)
    res = client.post("/api/invoices/validate", files=_pdf_uploads(), data={"job_id": job_id})
    assert res.status_code == 202, res.text
    inv_job = res.json()["job_id"]
    body = _wait(client, inv_job)
    assert body["status"] == "completed" and body["kind"] == "invoices"

    out = client.get(f"/api/jobs/{inv_job}/invoices").json()
    by_file = {r["file"]: r for r in out["results"]}
    assert by_file["INV-0002.pdf"]["status"] == MATCHED
    assert by_file["INV-0003.pdf"]["status"] == EXCEPTION and by_file["INV-0003.pdf"]["value_at_risk"] == 130.0
    assert _status(by_file["INV-0004.pdf"], "vendor_name") == MISMATCH
    assert _status(by_file["INV-0005.pdf"], "bank") == MISMATCH and _status(by_file["INV-0005.pdf"], "vendor_name") == OK
    assert by_file["INV-0099.pdf"]["status"] == NOT_FOUND
    s = out["summary"]
    assert (s["invoices"], s["matched"], s["exceptions"], s["not_found"], s["value_at_risk"]) == (5, 1, 3, 1, 130.0)

    report = client.get(f"/api/jobs/{inv_job}/download/invoices")
    assert report.status_code == 200
    wb = load_workbook(io.BytesIO(report.content), read_only=True)
    assert wb.sheetnames == ["Summary", "Invoice Results", "Line Items"]
    assert len(list(wb["Invoice Results"].iter_rows())) == 6


def test_validate_against_uploaded_payment_file_without_bank_columns(client):
    files = _pdf_uploads()[:1] + [("payment_file", ("payments.xlsx", syn.base_workbook(), XLSX))]
    inv_job = client.post("/api/invoices/validate", files=files).json()["job_id"]
    assert _wait(client, inv_job)["status"] == "completed"
    r = client.get(f"/api/jobs/{inv_job}/invoices").json()["results"][0]
    assert r["status"] == MATCHED and _status(r, "bank") == "unavailable"


def test_validate_requires_payment_data_and_supported_files(client):
    # Input problems are reported as 422 with a readable message, like the other upload endpoints.
    res = client.post("/api/invoices/validate", files=_pdf_uploads()[:1])
    assert res.status_code == 422 and "payment data" in res.json()["message"]
    res = client.post("/api/invoices/validate", files=[("invoices", ("x.exe", b"MZ", "application/octet-stream"))],
                      data={"job_id": "0" * 32})
    assert res.status_code == 422 and "unsupported file type" in res.json()["message"]
    bad = client.post("/api/invoices/validate", files=_pdf_uploads()[:1] + [("payment_file", ("p.xlsx", syn.bts_workbook(), XLSX))])
    assert bad.status_code == 422 and "invoice references" in bad.json()["message"]
