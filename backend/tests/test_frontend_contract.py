"""Static contract checks between the React front end and the API (no JS test runner is configured)."""
from __future__ import annotations

import re
from pathlib import Path

from app.main import app

SRC = Path(__file__).resolve().parents[2] / "src"


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_ui_upload_sections_use_generic_names():
    app_jsx = _read("App.jsx")
    titles = re.findall(r"<UploadCard\s+title=\"([^\"]+)\"", app_jsx)
    assert titles == ["Payment Data", "Network Data", "Supporting Documents"]


def test_ui_does_not_name_client_files_or_columns():
    # The product is generic: datasets are described by their content, never by a client's file or column names.
    ui = "".join(_read(n) for n in ("App.jsx", "GisView.jsx", "InvoiceView.jsx", "ResultsTable.jsx"))
    for name in ("BTS", "Operational Site List", "Latest Payment Data", "VENDOR_SITE_CODE", "Vendor Site Code",
                 "Account Number", "Invoice Number column", "T-number", "TNUMBER"):
        assert name not in ui, name


def test_ui_never_requests_a_rules_workbook():
    combined = _read("App.jsx") + _read("api.js")
    for forbidden in ("rules_file", "Rules workbook", "T Number Rules workbook", "base_file"):
        assert forbidden not in combined


def _function_body(js: str, name: str) -> str:
    start = js.index(f"function {name}")
    return js[start: js.index("\n}\n", start)]


def test_invoice_form_fields_match_api_parameters():
    sent = set(re.findall(r'form\.append\("([a-z_]+)"', _function_body(_read("api.js"), "validateInvoices")))
    assert sent == {"invoices", "payment_file", "job_id"}
    spec = app.openapi()
    ref = spec["paths"]["/api/invoices/validate"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
    assert sent <= set(spec["components"]["schemas"][ref.rsplit("/", 1)[-1]]["properties"])


def test_frontend_form_fields_match_api_parameters():
    api_js = _read("api.js")
    sent = set(re.findall(r'form\.append\("([a-z_]+)"', _function_body(api_js, "uploadForm")))
    assert sent == {"source_file", "supporting_files"}
    spec = app.openapi()
    for path in ("/api/validate", "/api/process"):
        ref = spec["paths"][path]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
        params = set(spec["components"]["schemas"][ref.rsplit("/", 1)[-1]]["properties"])
        assert sent <= params, (path, params)
        assert "rules_file" not in params and "base_file" not in params


def test_payment_and_network_data_are_mandatory_in_ui():
    # Network data maps payments to sites, which site benchmarking needs; supporting documents stay optional.
    app_jsx = _read("App.jsx")
    check = app_jsx[app_jsx.index("const localCheck"): app_jsx.index("const failRequest")]
    assert "source.length" in check and "network.length" in check and "support.length" not in check


def test_results_table_uses_records_endpoint_contract():
    from app.services.records import STATUS_FILTERS

    api_js, table = _read("api.js"), _read("ResultsTable.jsx")
    assert "/records?" in api_js
    line = next(ln for ln in api_js.splitlines() if "new URLSearchParams" in ln)
    sent = set(re.findall(r"\b(page_size|page|rule|status|q)\b(?=[,:} ])", line))
    params = {p["name"] for p in app.openapi()["paths"]["/api/jobs/{job_id}/records"]["get"]["parameters"]}
    assert sent == {"q", "status", "rule", "page", "page_size"}
    assert sent <= params
    ui_filters = set(re.findall(r'\["(\w+)", "[^"]+"\]', table))
    assert ui_filters == set(STATUS_FILTERS)
