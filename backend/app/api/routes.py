"""REST endpoints consumed by the React front end."""
from __future__ import annotations

import logging
import re
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.analytics.engine import run_analysis, run_query
from app.config import Settings, get_settings, load_rule_config
from app.core.errors import FileTooLargeError, FileValidationError, JobNotFoundError, JobNotReadyError
from app.core.text import safe_filename
from app.ingest.inputs import InputAssembler
from app.ingest.readers import UploadedFile, check_extension
from app.invoices.extract import INVOICE_EXTENSIONS
from app.invoices.matching import Ledger, ledger_from_payments, ledger_from_table
from app.invoices.service import build_report, run_invoice_validation
from app.output.master_layout import vendor_values
from app.output.writer import XLSX_MEDIA, OutputFile
from app.rules.loader import load_ruleset
from app.services.jobs import COMPLETED, Job, JobStore
from app.services.pipeline import ProcessOptions, assemble_inputs, describe_rules, run_gis_direct, run_pipeline
from app.services.records import MAX_PAGE_SIZE, STATUS_FILTERS, filter_records

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

CHUNK = 1024 * 1024
JobId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$", description="Job identifier returned by POST /api/process")]

_store: JobStore | None = None


def get_store() -> JobStore:
    global _store
    if _store is None:
        s = get_settings()
        _store = JobStore(ttl_seconds=s.job_ttl_minutes * 60, max_jobs=s.max_jobs_in_memory, workers=s.worker_threads)
    return _store


async def _read_upload(up: UploadFile | None, slot: str, settings: Settings, allowed: set[str] | None = None) -> UploadedFile | None:
    """Read an upload into memory, enforcing extension and size limits before the whole file is buffered."""
    if up is None or not up.filename:
        return None
    name = safe_filename(up.filename)
    try:
        check_extension(UploadedFile(name, b"x", slot), allowed or settings.extensions)
        buf = bytearray()
        while chunk := await up.read(CHUNK):
            buf.extend(chunk)
            if len(buf) > settings.max_file_size_bytes:
                raise FileTooLargeError(f"'{name}' exceeds the {settings.max_file_size_mb} MB file size limit.")
    finally:
        await up.close()  # removes any spooled temporary file
    return UploadedFile(name, bytes(buf), slot)


async def _read_all(source_file, supporting_files, settings: Settings):
    supporting_files = [f for f in (supporting_files or []) if f is not None and f.filename]
    if len(supporting_files) > settings.max_supporting_files:
        raise FileValidationError(f"At most {settings.max_supporting_files} supporting files can be uploaded at once.")
    source = await _read_upload(source_file, "source", settings)
    supporting = [await _read_upload(f, "supporting", settings) for f in supporting_files]
    return source, [s for s in supporting if s is not None]


@router.get("/health", summary="Backend status")
def health(settings: Settings = Depends(get_settings)):
    return {"status": "ok", "service": settings.app_name, "version": settings.api_version}


@router.get("/config", summary="Required files, expected columns and processing options")
def config(settings: Settings = Depends(get_settings)):
    rc = load_rule_config(settings.rule_config_path)
    roles = {
        role: {
            "label": spec.get("label", role),
            "upload": "source_file" if role == "source" else "supporting_files (optional)",
            "required_columns": spec.get("required", []),
            "required_any_of": spec.get("required_any", []),
            "optional_columns": spec.get("optional", []),
        }
        for role, spec in rc["file_roles"].items()
        if not role.startswith("_")
    }
    return {
        "scope": ["TNUMBER", "SITE ID"],
        "uploads": {"source_file": "required, one file", "supporting_files": "optional, zero or more files"},
        "datasets": roles,
        "rules": describe_rules(load_ruleset(rc)),
        "column_aliases": {k: v for k, v in rc["columns"].items()},
        "allowed_extensions": sorted(settings.extensions),
        "max_file_size_mb": settings.max_file_size_mb,
        "max_supporting_files": settings.max_supporting_files,
        "options": {
            "strict_matching": "When true, a record with conflicting or ambiguous results has the affected value withheld instead of keeping the highest-priority result.",
            "output_format": ["xlsx", "csv"],
        },
        "unresolved_tnumber_text": "cannot be derived",
    }


@router.post("/validate", summary="Validate uploaded files, worksheets and columns without generating output")
async def validate(
    source_file: UploadFile | None = File(None, description="Source file to process (XLSX/XLSB/XLS/CSV, any filename)"),
    supporting_files: list[UploadFile] | None = File(None, description="Optional reference files, identified by their columns"),
    settings: Settings = Depends(get_settings),
):
    source, supporting = await _read_all(source_file, supporting_files, settings)
    rc = load_rule_config(settings.rule_config_path)

    def work():
        body = assemble_inputs(rc, settings, source, supporting).to_dict()
        body["rules"] = describe_rules(load_ruleset(rc))
        return body

    return await run_in_threadpool(work)


@router.post("/process", status_code=202, summary="Start the T-number and Site ID derivation workflow")
async def process(
    source_file: UploadFile | None = File(None, description="Source file to process (XLSX/XLSB/XLS/CSV, any filename)"),
    supporting_files: list[UploadFile] | None = File(None, description="Optional reference files, identified by their columns"),
    strict_matching: bool = Form(False),
    output_format: Literal["xlsx", "csv"] = Form("xlsx"),
    settings: Settings = Depends(get_settings),
):
    source, supporting = await _read_all(source_file, supporting_files, settings)
    rc = load_rule_config(settings.rule_config_path)  # approved rules, reloaded for every job
    store = get_store()
    job = store.create()
    options = ProcessOptions(strict_matching=strict_matching, output_format=output_format)

    def stage(name: str, pct: int) -> None:
        job.stage, job.progress = name, max(job.progress, min(pct, 99))

    def work(j: Job) -> None:
        try:
            res = run_pipeline(rc, settings, source, supporting, options, stage, job_id=j.id)
        except FileValidationError as exc:
            j.validation = {"valid": False, "errors": exc.details or [exc.message]}
            raise
        j.validation = res.bundle.to_dict()
        j.validation["rules"] = describe_rules(res.ruleset)
        j.summary, j.metrics, j.preview, j.outputs = res.summary, res.result.metrics, res.preview, res.outputs
        j.records, j.gis = res.records, res.gis

    store.submit(job, work)
    log.info("Job %s queued (%d supporting file(s))", job.id[:8], len(supporting))
    return {"job_id": job.id, "status": job.status}


@router.get("/jobs/{job_id}", summary="Processing status and summary")
def job_status(job_id: JobId):
    return get_store().get(job_id).public()


@router.get("/jobs/{job_id}/records", summary="Search, filter and page through the derived rows of a completed job")
def job_records(
    job_id: JobId,
    q: str = Query("", max_length=100, description="Text to find in Vendor Site Code, ALT, TNUMBER, SITE ID, candidates or reason; or a row number"),
    status: Literal[tuple(STATUS_FILTERS)] = Query("all", description="Quick filter"),
    rule: str = Query("", max_length=10, pattern=r"^[A-Za-z0-9]*$", description="Rule ID used for TNUMBER or SITE ID, e.g. R1"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
):
    job = get_store().get(job_id)
    if job.status != COMPLETED:
        raise JobNotReadyError("Rows are available only after processing completes successfully.")
    return filter_records(job.records, q=q, status=status, rule=rule, page=page, page_size=page_size)


def _completed_job(job_id: str) -> Job:
    job = get_store().get(job_id)
    if job.status != COMPLETED:
        raise JobNotReadyError("Available only after the master database has been generated successfully.")
    return job


@router.post("/gis", summary="Build the GIS view without T-number derivation")
async def gis_direct(
    source_file: UploadFile | None = File(None, description="Optional payment file (Site ID or Vendor Site Code column)"),
    supporting_files: list[UploadFile] | None = File(None, description="Operational Site List Summary file(s)"),
    settings: Settings = Depends(get_settings),
):
    payments, site_files = await _read_all(source_file, supporting_files, settings)
    rc = load_rule_config(settings.rule_config_path)
    bundle, gis = await run_in_threadpool(run_gis_direct, rc, settings, payments, site_files)
    # Stored like a finished job so the existing GET /api/jobs/{job_id}/gis endpoints serve it.
    job = get_store().create()
    job.validation, job.gis, job.kind = bundle.to_dict(), gis, "gis"
    job.status, job.stage, job.progress, job.finished_at = COMPLETED, "completed", 100, time.time()
    log.info("GIS job %s built without derivation (%d site file(s))", job.id[:8], len(site_files))
    return {"job_id": job.id, "status": job.status, "mode": gis.mode}


@router.get("/jobs/{job_id}/gis", summary="Sites from the Operational Site List, linked to the run's master-database payments")
def job_gis(job_id: JobId):
    return _completed_job(job_id).gis.summary()


@router.get("/jobs/{job_id}/gis/sites/{site_id}", summary="One site's details and its master-database payment rows")
def job_gis_site(job_id: JobId, site_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9]{1,20}$")]):
    detail = _completed_job(job_id).gis.site(site_id)
    if detail is None:
        raise JobNotFoundError("Site not found in this run.")
    return detail


def _invoice_ledger(job_id: str | None, payment: UploadedFile | None, settings: Settings) -> Ledger:
    """Payment data the invoices are checked against: an uploaded payment file, else the run's master database."""
    if payment is not None:
        rc = load_rule_config(settings.rule_config_path)
        assembler = InputAssembler(rc, allowed_ext=settings.extensions, scan_rows=settings.header_scan_rows)
        ledger = ledger_from_table(assembler.invoice_data(payment))
    elif job_id:
        gis = _completed_job(job_id).gis
        if gis is None:
            raise JobNotReadyError("This run has no master database to validate against.")
        if not gis.fields.get("invoice_number"):
            raise FileValidationError("The master data has no invoice references, so invoices cannot be matched. "
                                      "Upload payment data that includes invoice references instead.")
        ledger = ledger_from_payments(gis.all_payments, "Master data (latest run)",
                                      lambda vendor, code: vendor_values(vendor or code))
    else:
        raise FileValidationError("Choose the payment data to validate against: the master data of a completed run, "
                                  "or uploaded payment data.")
    if not ledger.rows:
        raise FileValidationError("The payment data has no invoice numbers to match against.")
    return ledger


@router.post("/invoices/validate", status_code=202, summary="Read invoices (text layer or OCR) and check them against payment data")
async def validate_invoices(
    invoices: list[UploadFile] = File(..., description="Invoice documents: PDF, PNG, JPG, TIFF, BMP or WEBP"),
    payment_file: UploadFile | None = File(None, description="Payment data with an Invoice Number column (XLSX/XLSB/XLS/CSV)"),
    job_id: str | None = Form(None, pattern=r"^[0-9a-f]{32}$", description="Completed run whose master database is used"),
    settings: Settings = Depends(get_settings),
):
    uploads = [f for f in invoices if f is not None and f.filename]
    if not uploads:
        raise FileValidationError("Upload at least one invoice.")
    if len(uploads) > settings.max_invoice_files:
        raise FileValidationError(f"At most {settings.max_invoice_files} invoices can be validated at once.")
    docs = [await _read_upload(f, "invoice", settings, INVOICE_EXTENSIONS) for f in uploads]
    payment = await _read_upload(payment_file, "source", settings)
    ledger = await run_in_threadpool(_invoice_ledger, job_id, payment, settings)

    store = get_store()
    job = store.create()
    job.kind, job.detail = "invoices", f"Queued {len(docs)} invoice(s)"

    def work(j: Job) -> None:
        def progress(done: int, total: int) -> None:
            j.stage, j.progress = "invoice_extract", 5 + int(90 * done / total)
            j.detail = f"Reading invoice {done + 1} of {total}"

        result = run_invoice_validation(docs, ledger, progress)
        j.invoices, j.detail = result, f"{len(docs)} invoice(s) validated"
        j.outputs["invoices"] = OutputFile(f"invoice_validation_{j.id[:8]}.xlsx", XLSX_MEDIA, lambda: build_report(result))

    store.submit(job, work)
    log.info("Invoice job %s queued (%d invoice(s), %d data row(s))", job.id[:8], len(docs), ledger.row_count)
    return {"job_id": job.id, "status": job.status}


@router.get("/jobs/{job_id}/invoices", summary="Invoice validation results")
def job_invoices(job_id: JobId):
    job = _completed_job(job_id)
    if job.invoices is None:
        raise JobNotFoundError("This job is not an invoice validation.")
    return job.invoices


@router.get("/jobs/{job_id}/download/invoices", summary="Download the invoice validation report")
def download_invoices(job_id: JobId):
    return _download(job_id, "invoices")


class AnalyticsQuery(BaseModel):
    """One check on an analysed worksheet. Columns are given by position (``index`` in the column profile)."""

    dataset: str = Field(pattern=r"^d\d{1,2}$", description="Worksheet id from the analysis")
    type: Literal["group", "multi", "duplicates", "filter"]
    keys: list[int] = Field(default_factory=list, max_length=60, description="Group-by / key columns")
    values: list[int] = Field(default_factory=list, max_length=10, description="multi: columns that should hold one value per key")
    op: str = Field("rows", max_length=12, description="group: rows|distinct|sum|avg; filter: blank|not_blank|equals|contains|gt|lt")
    column: int | None = Field(None, description="group: column measured; filter: column tested")
    value: str = Field("", max_length=200, description="filter: value compared with")
    limit: int = Field(500, ge=1, le=2000)


@router.post("/analytics", summary="Profile any tabular data: recognised columns, breakdowns and red flags")
async def analytics(
    files: list[UploadFile] = File(..., description="Any data files (XLSX/XLSB/XLS/CSV); every worksheet is analysed"),
    settings: Settings = Depends(get_settings),
):
    uploads = [f for f in files if f is not None and f.filename]
    if not uploads:
        raise FileValidationError("Add at least one data file to analyse.")
    if len(uploads) > settings.max_supporting_files + 1:
        raise FileValidationError(f"At most {settings.max_supporting_files + 1} files can be analysed at once.")
    data = [await _read_upload(f, "analytics", settings) for f in uploads]
    result = await run_in_threadpool(run_analysis, data, settings.extensions, settings.header_scan_rows)
    # Stored like a finished job, so the loaded data stays available for custom checks until it expires.
    job = get_store().create()
    job.analytics, job.kind = result, "analytics"
    job.status, job.stage, job.progress, job.finished_at = COMPLETED, "completed", 100, time.time()
    log.info("Analytics job %s: %d file(s), %d worksheet(s)", job.id[:8], len(data), len(result.datasets))
    return {"job_id": job.id, **result.report}


def _analysis(job_id: str):
    job = get_store().get(job_id)
    if job.analytics is None:
        raise JobNotFoundError("This job is not a data analysis.")
    return job.analytics


@router.get("/jobs/{job_id}/analytics", summary="Analysis of an earlier upload")
def job_analytics(job_id: JobId):
    return {"job_id": job_id, **_analysis(job_id).report}


@router.post("/jobs/{job_id}/analytics/query", summary="Run a custom check on analysed data")
async def analytics_query(job_id: JobId, query: AnalyticsQuery):
    analysis = _analysis(job_id)
    return await run_in_threadpool(run_query, analysis.dataset(query.dataset), query.model_dump())


def _download(job_id: str, name: str) -> Response:
    out = get_store().output(job_id, name)
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", out.filename)
    return Response(
        content=out.content,
        media_type=out.media_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "no-store"},
    )


@router.get("/jobs/{job_id}/download/master", summary="Download the master output workbook")
def download_master(job_id: JobId):
    return _download(job_id, "master")


@router.get("/jobs/{job_id}/download/mapping", summary="Download the mapping summary")
def download_mapping(job_id: JobId):
    return _download(job_id, "mapping")


@router.get("/jobs/{job_id}/download/exceptions", summary="Download the exception report")
def download_exceptions(job_id: JobId):
    return _download(job_id, "exceptions")
