"""Application settings, loaded from environment variables (prefix ``NCA_``) or ``backend/.env``."""
from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RULE_CONFIG = BACKEND_DIR / "config" / "rule_config.json"
DEFAULT_DATA_DIR = BACKEND_DIR / "data"  # ignored by Git and not served by the API


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NCA_", env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "KNOT - KPMG Network Optimization Tool"
    api_version: str = "1.0.0"

    # Comma-separated list of browser origins allowed to call the API.
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    max_file_size_mb: int = Field(default=200, ge=1)
    max_supporting_files: int = Field(default=10, ge=1)
    allowed_extensions: str = ".xlsx,.xlsb,.xls,.csv"
    # Invoice documents validated in one batch (PDF or image; each within max_file_size_mb).
    max_invoice_files: int = Field(default=50, ge=1)

    # Rows scanned from the top of each worksheet when looking for the header row.
    header_scan_rows: int = Field(default=50, ge=1)

    # Completed jobs (and their output files) are discarded from memory after this many minutes.
    job_ttl_minutes: int = Field(default=60, ge=1)
    max_jobs_in_memory: int = Field(default=20, ge=1)
    worker_threads: int = Field(default=2, ge=1)

    # Authoritative, version-controlled rule configuration (approved rules, column aliases, identifier formats,
    # patterns, priorities, recognised suffixes). Loaded at start-up and again for every processing job.
    rule_config_path: str = str(DEFAULT_RULE_CONFIG)

    # SQLAlchemy URL of the persistent database, read from KNOT_DATABASE_URL (no NCA_ prefix). Empty means the
    # local SQLite file backend/data/knot.db. Credentials belong in the environment or backend/.env, never in code.
    database_url: str = Field(default="", validation_alias="KNOT_DATABASE_URL")

    # Storage locations (KNOT_ prefix, like the database). A relative path is resolved against the backend folder;
    # empty means the default under backend/data/, which is ignored by Git. Read them through the helpers below.
    report_dir_setting: str = Field(default="", validation_alias="KNOT_REPORT_DIR")
    backup_dir_setting: str = Field(default="", validation_alias="KNOT_BACKUP_DIR")
    rehearsal_dir_setting: str = Field(default="", validation_alias="KNOT_REHEARSAL_DIR")
    # Defaults for the importers' --source-dir, --profile and --source arguments. Empty means the argument is required
    # (for the profile: the generic example).
    source_dir_setting: str = Field(default="", validation_alias="KNOT_SOURCE_DIR")
    import_profile_setting: str = Field(default="", validation_alias="KNOT_IMPORT_PROFILE")
    maintenance_source_setting: str = Field(default="", validation_alias="KNOT_MAINTENANCE_SOURCE")
    # Folder for evidence files uploaded in the application (photographs, documents). Never served directly and never
    # in Git: a file is returned only through the API, by its record.
    evidence_dir_setting: str = Field(default="", validation_alias="KNOT_EVIDENCE_DIR")
    max_evidence_mb: int = Field(default=10, ge=1, le=100, validation_alias="KNOT_MAX_EVIDENCE_MB")

    # The date demonstration figures are measured against ("overdue", "upcoming"), so that a demonstration does not
    # change with the calendar of the machine it runs on. ISO format (YYYY-MM-DD).
    demo_reference_date: dt.date = Field(default=dt.date(2026, 12, 10), validation_alias="KNOT_DEMO_REFERENCE_DATE")

    # Start-up refuses a database that is missing or not at the revision this code requires (app.db.schema). Only
    # the automated tests, which build their own throwaway databases, turn this off.
    schema_check: bool = Field(default=True, validation_alias="KNOT_SCHEMA_CHECK")
    # Local diagnostics (/api/diagnostics/database: database path, revision, integrity). Off unless switched on in
    # backend/.env, and answered only to requests from this machine.
    local_diagnostics: bool = Field(default=False, validation_alias="KNOT_LOCAL_DIAGNOSTICS")

    log_level: str = "INFO"

    @staticmethod
    def _path(value: str, default: Path | None) -> Path | None:
        value = value.strip()
        if not value:
            return default
        path = Path(value)
        return path if path.is_absolute() else BACKEND_DIR / path

    @property
    def report_dir(self) -> Path:
        """Folder for import reports (operator records: never served, never in Git)."""
        return self._path(self.report_dir_setting, DEFAULT_DATA_DIR / "import_reports")

    @property
    def backup_dir(self) -> Path:
        return self._path(self.backup_dir_setting, DEFAULT_DATA_DIR / "backups")

    @property
    def rehearsal_dir(self) -> Path:
        return self._path(self.rehearsal_dir_setting, DEFAULT_DATA_DIR / "rehearsal")

    @property
    def evidence_dir(self) -> Path:
        return self._path(self.evidence_dir_setting, DEFAULT_DATA_DIR / "evidence")

    @property
    def source_dir(self) -> Path | None:
        return self._path(self.source_dir_setting, None)

    @property
    def import_profile(self) -> Path | None:
        return self._path(self.import_profile_setting, None)

    @property
    def maintenance_source(self) -> Path | None:
        return self._path(self.maintenance_source_setting, None)

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def extensions(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_extensions.split(",") if e.strip()}

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


def load_rule_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the authoritative business rule configuration JSON."""
    cfg_path = Path(path or get_settings().rule_config_path)
    with cfg_path.open(encoding="utf-8") as fh:
        return json.load(fh)
