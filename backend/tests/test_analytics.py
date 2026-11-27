"""Data analytics: column recognition from headers and values, automatic red flags, breakdowns and custom checks."""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.analytics.engine import run_analysis, run_query
from app.ingest.readers import UploadedFile
from app.main import app

EXT = {".xlsx", ".xls", ".csv"}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(rows, title_rows=0, sheet="Data") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for _ in range(title_rows):
        ws.append(["Report generated for testing"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _network() -> bytes:
    rows = [["Site ID", "Site Name", "Province", "Region", "GPS_LATITUDE", "GPS_LONGITUDE", "Site Status"]]
    provinces = ["Gauteng", "Gauteng", "Western Cape", "KwaZulu-Natal"]
    for i in range(40):
        rows.append([1000 + i, f"Site {i}", provinces[i % 4], "North" if i % 2 else "South",
                     -26.0 - i / 100, 28.0 + i / 100, "Active"])
    rows.append([1000, "Site 0", "Gauteng", "North", -29.5, 30.25, "Active"])       # second location for site 1000
    rows.append([1001, "Site 1", "GAUTENG ", "North", -26.01, 28.01, "Active"])      # same site, province spelt differently
    rows.append([2000, "Site X", "Limpopo", "North", 0, 28.5, "Active"])              # zero latitude
    return _xlsx(rows, title_rows=2)


def _erp() -> bytes:
    rows = [["Vendor Name", "Vendor Number", "Bank Account Num", "Bank Name", "Invoice Number", "Invoice Amount", "Payment Date"]]
    for i in range(30):
        rows.append([f"Vendor {i % 10}", f"V{i % 10:03d}", f"62000000{i % 10:02d}", "Nedbank", f"INV-{i:04d}", 1000.0 + i, f"2025-0{1 + i % 3}-15"])
    rows.append(["Vendor 3", "V003", "9999999999", "Nedbank", "INV-9001", 500.0, "2025-03-20"])   # second bank account
    rows.append(["Vendor 77", "V077", "6200000004", "Nedbank", "INV-9002", 250.0, "2025-03-21"])  # account shared with Vendor 4
    rows.append(["Vendor 5", "V005", "6200000005", "Nedbank", "INV-0005", 1005.0, "2025-03-15"])  # paid twice
    rows.append(["Vendor 6", "V006", "6200000006", "Nedbank", "INV-9003", 900000.0, "2025-03-22"])  # outlier
    return _xlsx(rows)


def _analyse(data: bytes, name="data.xlsx"):
    a = run_analysis([UploadedFile(name, data, "analytics")], EXT, 50)
    return a, a.report["datasets"][0]


def _roles(report) -> dict[str, str]:
    return {c["name"]: c["role"] for c in report["columns"]}


def _titles(report, severity=None) -> list[str]:
    return [f["title"] for f in report["findings"] if severity in (None, f["severity"])]


def test_network_data_columns_breakdowns_and_site_red_flags():
    analysis, rep = _analyse(_network())
    assert rep["header_row"] == 3 and rep["rows"] == 43  # title rows above the header are skipped
    assert _roles(rep) == {"Site ID": "site", "Site Name": "site", "Province": "geography", "Region": "geography",
                           "GPS_LATITUDE": "latitude", "GPS_LONGITUDE": "longitude", "Site Status": "category"}

    # How many sites in which province: distinct sites, not rows.
    chart = next(c for c in rep["breakdowns"] if c["title"] == "Distinct Site ID by Province")
    counts = {i["label"]: i["value"] for i in chart["items"]}
    assert counts["Gauteng"] == 20 and counts["Western Cape"] == 10 and counts["Limpopo"] == 1

    flag = next(f for f in rep["findings"] if f["title"] == "Site ID with more than one location")
    assert flag["severity"] == "high" and flag["count"] == 1 and flag["examples"][0].startswith("1000:")
    assert "Inconsistent spelling in Province" in _titles(rep)
    assert "Invalid GPS_LATITUDE values" in _titles(rep)
    assert "Site ID with more than one Region" in _titles(rep)  # site 1000 is listed under North and South
    # 'Gauteng' and 'GAUTENG ' are one value, so site 1001 is not reported under two provinces.
    assert "Site ID with more than one Province" not in _titles(rep)

    res = run_query(analysis.datasets[0], flag["query"])
    assert res["total"] == 1 and res["rows"][0][0] == "1000" and res["rows"][0][1] == 2 and "-29.5" in res["rows"][0][2]


def test_erp_data_vendor_bank_red_flags_and_duplicate_payments():
    _, rep = _analyse(_erp())
    roles = _roles(rep)
    assert roles["Vendor Name"] == "vendor" and roles["Bank Account Num"] == "bank_account"
    assert roles["Invoice Number"] == "invoice" and roles["Invoice Amount"] == "amount" and roles["Payment Date"] == "date"
    high = _titles(rep, "high")
    assert "Vendor Number with more than one Bank Account Num" in high
    assert "Bank Account Num shared by more than one Vendor Number" in high
    assert "Possible duplicate payments" in high
    assert "Unusually large Invoice Amount" in _titles(rep)
    assert any(c["title"].startswith("Rows per month") for c in rep["breakdowns"])
    assert {"label": "Total Invoice Amount", "value": pytest.approx(932190.0)} in rep["highlights"]


def test_columns_are_recognised_from_values_when_headers_say_nothing():
    rows = [["Ref", "A", "B", "Kind", "When"]]
    for i in range(30):
        rows.append([f"K{i:04d}", -26.12345 - i / 1000, 28.54321 + i / 1000, "Rooftop" if i % 3 else "Tower", f"{1 + i % 28:02d}/03/2025"])
    _, rep = _analyse(_xlsx(rows))
    assert _roles(rep) == {"Ref": "identifier", "A": "latitude", "B": "longitude", "Kind": "category", "When": "date"}


def test_custom_checks_on_any_columns():
    analysis, rep = _analyse(_erp())
    ds = analysis.datasets[0]
    col = {c["name"]: c["index"] for c in rep["columns"]}

    res = run_query(ds, {"type": "group", "keys": [col["Vendor Name"]], "op": "sum", "column": col["Invoice Amount"]})
    assert res["columns"] == ["Vendor Name", "Total Invoice Amount", "Share %"] and res["rows"][0][0] == "Vendor 6"

    res = run_query(ds, {"type": "multi", "keys": [col["Vendor Name"]], "values": [col["Bank Account Num"], col["Bank Name"]]})
    assert [r[0] for r in res["rows"]] == ["Vendor 3"]

    res = run_query(ds, {"type": "duplicates", "keys": [col["Invoice Number"]]})
    assert res["rows"] == [["INV-0005", 2]]

    res = run_query(ds, {"type": "filter", "column": col["Invoice Amount"], "op": "gt", "value": "5,000"})
    assert res["total"] == 1 and res["columns"][0] == "Row" and "Vendor 6" in res["rows"][0]

    res = run_query(ds, {"type": "group", "keys": [col["Vendor Name"]], "op": "rows", "limit": 3})
    assert len(res["rows"]) == 3 and res["truncated"] and res["total"] == 11


def test_csv_and_multiple_worksheets():
    csv = "site;town\nA1;Durban\nA2;Durban\nA3;Paarl\n".encode()
    analysis = run_analysis([UploadedFile("sites.csv", csv, "analytics"), UploadedFile("erp.xlsx", _erp(), "analytics")], EXT, 50)
    assert [(d["file"], d["rows"]) for d in analysis.report["datasets"]] == [("sites.csv", 3), ("erp.xlsx", 34)]
    assert analysis.report["datasets"][0]["breakdowns"][0]["title"] == "Distinct site by town"


def test_analytics_api_round_trip():
    with TestClient(app) as client:
        res = client.post("/api/analytics", files=[("files", ("network.xlsx", _network(), XLSX))])
        assert res.status_code == 200, res.text
        body = res.json()
        ds = body["datasets"][0]
        flag = next(f for f in ds["findings"] if f["severity"] == "high")
        out = client.post(f"/api/jobs/{body['job_id']}/analytics/query", json=flag["query"])
        assert out.status_code == 200 and out.json()["total"] == 1
        assert client.get(f"/api/jobs/{body['job_id']}/analytics").json()["datasets"][0]["rows"] == 43

        bad = client.post(f"/api/jobs/{body['job_id']}/analytics/query", json={"dataset": "d0", "type": "group", "keys": [99]})
        assert bad.status_code == 422 and "does not exist" in bad.json()["message"]
        none = client.post("/api/analytics", files=[("files", ("x.exe", b"MZ", "application/octet-stream"))])
        assert none.status_code == 422
