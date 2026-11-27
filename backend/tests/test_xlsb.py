"""Excel binary workbooks (.xlsb) are accepted wherever data files are: reading, validation, analytics, invoices.

``fixtures/payments.xlsb`` is a small synthetic workbook saved by Excel: a title row, the header on row 3, twelve
payment rows with a real date column, and a second worksheet.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.analytics.engine import run_analysis
from app.config import get_settings
from app.core.errors import FileValidationError
from app.ingest.readers import UploadedFile, read_raw_sheets
from app.main import app
from samples import invoices as demo
from samples import synthetic as syn

XLSB = (Path(__file__).parent / "fixtures" / "payments.xlsb").read_bytes()
XLSB_MEDIA = "application/vnd.ms-excel.sheet.binary.macroEnabled.12"
EXT = {".xlsx", ".xlsb", ".xls", ".csv"}


def test_xlsb_is_an_allowed_extension_by_default():
    assert ".xlsb" in get_settings().extensions


def test_xlsb_sheets_are_read_and_dates_restored():
    sheets = read_raw_sheets(UploadedFile("payments.xlsb", XLSB, "source"), EXT)
    assert list(sheets) == ["Payments", "Notes"]
    grid = sheets["Payments"]
    assert grid.iat[2, 0] == "Invoice Number" and grid.iat[3, 0] == "INV-1000"
    assert grid.iat[3, 3] == dt.datetime(2025, 1, 15)  # stored as serial 45672, restored under the 'Payment Date' heading
    assert grid.iat[3, 4] == 1000.5 and grid.iat[3, 1] == 6540  # amounts and codes are left as numbers


def test_invalid_xlsb_files_are_rejected():
    with pytest.raises(FileValidationError, match="not a valid .xlsb"):
        read_raw_sheets(UploadedFile("fake.xlsb", b"not a workbook", "source"), EXT)
    with pytest.raises(FileValidationError, match="not an Excel .xlsb"):  # an .xlsx renamed to .xlsb
        read_raw_sheets(UploadedFile("renamed.xlsb", syn.base_workbook(), "source"), EXT)
    with pytest.raises(FileValidationError, match="unsupported file type"):
        read_raw_sheets(UploadedFile("payments.xlsb", XLSB, "source"), {".xlsx"})


def test_xlsb_in_data_analytics():
    rep = run_analysis([UploadedFile("payments.xlsb", XLSB, "analytics")], EXT, 50).report["datasets"][0]
    assert (rep["sheet"], rep["header_row"], rep["rows"]) == ("Payments", 3, 12)
    roles = {c["name"]: c["role"] for c in rep["columns"]}
    assert roles["Payment Date"] == "date" and roles["Payment Amount"] == "amount" and roles["Province"] == "geography"
    assert any(c["title"] == "Distinct VENDOR_SITE_CODE by Province" for c in rep["breakdowns"])


def test_xlsb_through_the_api():
    with TestClient(app) as client:
        # Master data inputs: the payment data as .xlsb with the usual reference workbooks.
        files = [("source_file", ("payments.xlsb", XLSB, XLSB_MEDIA)),
                 ("supporting_files", ("b.xlsx", syn.bts_workbook(), "application/octet-stream")),
                 ("supporting_files", ("o.xlsx", syn.ops_workbook(), "application/octet-stream"))]
        res = client.post("/api/validate", files=files)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["valid"] and body["source_rows"] == 12

        res = client.post("/api/analytics", files=[("files", ("payments.xlsb", XLSB, XLSB_MEDIA))])
        assert res.status_code == 200 and len(res.json()["datasets"]) == 2

        # Invoice validation against uploaded payment data in .xlsb (the fixture has no matching invoice: 'not found').
        pdf = demo.demo_invoices()["INV-0002.pdf"]
        res = client.post("/api/invoices/validate", files=[("invoices", ("INV-0002.pdf", pdf, "application/pdf")),
                                                           ("payment_file", ("payments.xlsb", XLSB, XLSB_MEDIA))])
        assert res.status_code == 202, res.text
        assert "xlsb" in " ".join(client.get("/api/config").json()["allowed_extensions"])
