# Network Cost Assurance – T-number & Site ID backend

FastAPI service used by the React front end of **KPMG - Telecom Solution - Network Cost Assurance and Optimisation**.

**Current scope:** derive `TNUMBER` and `SITE ID` for every record of the uploaded source file, with full traceability,
and produce a master database in the final column layout (section 6). In that layout, vendor, banking, address and
lease fields are **synthetic demo values**: they are never read from any input.

Everything runs locally. No data is sent to external services. Uploaded files and generated outputs are held in
process memory only and are discarded after `NCA_JOB_TTL_MINUTES` (default 60 minutes).

---

## 1. Set up and run (Windows)

Prerequisites: Python 3.11 or later (tested with 3.13) and Node.js LTS.

### 1.1 Create and activate a virtual environment

PowerShell:

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project\backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use
Command Prompt instead:

```bat
cd /d "D:\KPMG Automation\KPMG-Demo-Project\backend"
.venv\Scripts\activate.bat
```

### 1.2 Install backend dependencies

```powershell
python -m pip install -r requirements.txt
```

### 1.3 Start the FastAPI server

From the project root, in any terminal:

```powershell
npm run backend
```

This runs `start-knot-backend.ps1`, which uses the project's virtual environment, takes the database and evidence
folder from `backend\.env`, prints the database and its migration revision, checks it read-only, and then starts
Uvicorn on `127.0.0.1:8000`. In VS Code the same launcher is the **KNOT backend** launch configuration and the
**KNOT: start backend** task. If the port is already taken it says by what, and starts nothing.

The database is never created or migrated at start-up. A start stops with a clear message when the configured
database is missing or is not at the migration revision the code requires; there is no fallback to another database.
To see what the backend would use without starting it:

```powershell
npm run backend:check                 # or, from backend:  python -m app.db.check --full
```

With `KNOT_LOCAL_DIAGNOSTICS=true` in `backend\.env`, <http://127.0.0.1:8000/api/diagnostics/database> reports the
same (database, revision, required revision, tables; add `?full=true` for the integrity checks). It answers only
requests from the same machine and is off by default.

`python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` still works, from `backend` or the project root,
and is subject to the same start-up check.

- Health check: <http://127.0.0.1:8000/api/health>
- Interactive API documentation: <http://127.0.0.1:8000/docs>

Optional settings go in `backend\.env` (copy `backend\.env.example`). The main ones are `NCA_ALLOWED_ORIGINS`,
`NCA_MAX_FILE_SIZE_MB` and `NCA_RULE_CONFIG_PATH`.

### 1.4 Start the existing React front end

Open a **second** terminal:

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project"
npm install
npm run dev
```

Open the URL printed by Vite, normally <http://localhost:5173>.

### 1.5 Configure the local API URL

The front end calls `http://localhost:8000` by default. To change it:

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project"
Copy-Item .env.example .env.local
notepad .env.local      # set VITE_API_BASE_URL=http://<host>:<port>
```

Restart `npm run dev` after changing it. If the front end runs on a different origin, add that origin to
`NCA_ALLOWED_ORIGINS` in `backend\.env` and restart the backend.

### 1.6 Run the automated tests

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project\backend"
.\.venv\Scripts\Activate.ps1
python -m pytest
```

The tests use synthetic data only (`samples/synthetic.py`).

### 1.7 Process a synthetic sample workbook

Generate the sample files:

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project\backend"
python -m samples.synthetic
```

This writes three files to `backend\samples\output\`:

| File | Upload section in the UI |
| --- | --- |
| `Synthetic_Source_File.xlsx` | **Source File** |
| `Synthetic_BTS_Site_Report_Schedule.xlsx` | **Supporting Data File(s)** (optional) |
| `Synthetic_Operational_Site_List_Summary.xlsx` | **Supporting Data File(s)** (optional) |

In the UI: upload the source file, plus any supporting files you want to use. Click **Validate files**, then click
**Run T-number & Site ID derivation**. Running with only the source file also works: the reference look-ups (R1, R28)
are skipped and reported against the affected records.

Without the UI (PowerShell, backend running):

```powershell
cd "D:\KPMG Automation\KPMG-Demo-Project\backend\samples\output"
curl.exe -F "source_file=@Synthetic_Source_File.xlsx" `
         -F "supporting_files=@Synthetic_BTS_Site_Report_Schedule.xlsx" `
         -F "supporting_files=@Synthetic_Operational_Site_List_Summary.xlsx" `
         -F "strict_matching=false" -F "output_format=xlsx" `
         http://127.0.0.1:8000/api/process
# -> {"job_id":"<job_id>","status":"queued"}
curl.exe http://127.0.0.1:8000/api/jobs/<job_id>
```

### 1.8 Maintaining the T-number rules

The approved rules live in the backend, in the version-controlled file `config/rule_config.json`, and users never
upload them. The file is checked when the server starts (a malformed file stops start-up) and reloaded for every
processing job.

- `rules`: one entry per approved rule, with its `id`, rule `kind`, source `column`, `status` and the approved
  `description`.
  - `status` is `approved` or `requires_confirmation`. A rule with `requires_confirmation` is reported but never
    executed.
  - The rule kinds are listed in `app/rules/catalog.py`.
- `patterns`: the regular expression for each pattern kind.
- `recognised_suffixes`: the approved suffixes for R7 and R21.
- `derivation`: priorities and the T-number composition switch.
- `version`: change it whenever the rules change. It is printed in every Processing Summary.

After editing the file, restart the backend and run `python -m pytest`.

### 1.9 Download the master workbook and reports

- **UI:** after the run completes, use **Master workbook**, **Mapping summary** and **Exception report**, or the
  sidebar links *Master database*, *Mapping review* and *Exceptions & review*.
- **API:**

```powershell
curl.exe -o master_database.xlsx  http://127.0.0.1:8000/api/jobs/<job_id>/download/master
curl.exe -o mapping_summary.xlsx  http://127.0.0.1:8000/api/jobs/<job_id>/download/mapping
curl.exe -o exception_report.xlsx http://127.0.0.1:8000/api/jobs/<job_id>/download/exceptions
```

The master workbook is always `.xlsx`. The mapping and exception reports follow the **Report format** option
(`.xlsx` or `.csv`).

---

## 2. API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Backend status |
| GET | `/api/config` | Upload contract, datasets and expected columns, approved rules, limits, options |
| POST | `/api/validate` | Validate files, worksheets, header rows and columns. Does not generate output. |
| POST | `/api/process` | Start a derivation job (returns `202` with a `job_id`) |
| GET | `/api/jobs/{job_id}` | Status, stage, progress, metrics, summary, 100-row preview |
| GET | `/api/jobs/{job_id}/records` | Search, filter and page through every derived row: `q` (text or row number), `status` (`all`, `tnumber_derived`, `tnumber_unresolved`, `site_id_unresolved`, `conflict`, `overridden`), `rule` (e.g. `R1`), `page`, `page_size` (max 500) |
| POST | `/api/gis` | GIS view without derivation: `supporting_files` = Operational Site List file(s), optional `source_file` = payment file. Returns a `job_id` for the two GIS endpoints below |
| GET | `/api/jobs/{job_id}/gis` | GIS view: sites from the Operational Site List (with coordinates, region, owner) and their linked payment counts and totals |
| GET | `/api/jobs/{job_id}/gis/sites/{site_id}` | One site's details and its payment rows from the master database (Vendor Name, VENDOR_SITE_CODE, Payment Date, Payment Amount) |
| GET | `/api/jobs/{job_id}/download/master` | Master workbook (6 sheets) |
| GET | `/api/jobs/{job_id}/download/mapping` | Mapping summary |
| GET | `/api/jobs/{job_id}/download/exceptions` | Exception report |

Multipart fields for `validate` and `process`:

- `source_file`: exactly one file, with any filename;
- `supporting_files`: optional; repeat the field once per file, or omit it entirely.

`process` also accepts `strict_matching` (`true`/`false`) and `output_format` (`xlsx`/`csv`).

---

## 3. Input files

There are two kinds of upload:

- **Source File** (required): the dataset to process. Every row is kept in the output, and the filename doesn't
  matter.
- **Supporting Data File(s)** (optional, zero or more): reference data. Each worksheet is identified from its
  columns.

| Dataset | Required columns (case- and punctuation-insensitive) | Needed for |
| --- | --- | --- |
| Source file | `VENDOR_SITE_CODE` **or** `Vendor Site`; optional `VENDOR_SITE_CODE_ALT` | everything |
| BTS Site Report Schedule (supporting) | `VENDOR_SITE_CODE`, `T number`; optional `VENDOR_SITE_CODE_ALT`, `Site ID` | R1, X-code validation, ALT values when the source has none |
| Operational Site List Summary (supporting) | `Account Number`, `Site ID`; optional for the GIS view: `Site Name`, `Region`, `Property Owner`, `Latitude` + `Longitude` (or one `Coordinates` column) | R28, X-code validation, GIS map |
| Latest Payment Data (supporting) | `Vendor Site` | recorded only (see section 8) |

- **No supporting dataset is mandatory.** If one is missing, the rules that need it are skipped. The exception report
  records this against each record that stayed unresolved (`MISSING_REFERENCE_DATA`).
- **Files are identified by their columns, not by filename.** A filename is used only to break a tie between two
  datasets whose columns a worksheet matches equally well.
- **Unusable supporting files don't stop the run.** A file that is unreadable, or matches no dataset, is reported
  as a warning.
- **Multiple files and worksheets:**
  - one workbook can hold several datasets in different worksheets;
  - several files of the same dataset are combined, and conflicts between them are flagged.
- **Header rows:** the worksheet and header row are detected automatically, and title rows above the header are
  allowed.

---

## 4. How the rules are applied

1. **Rule source:** the rules come from `config/rule_config.json` (section 1.8). Each rule names its kind and source
   column explicitly, so nothing depends on how a description is worded.
2. **Rules that are not executed** are listed for business confirmation. This applies to a rule:
   - with status `requires_confirmation`;
   - whose column is not configured;
   - that needs configuration the business has not approved yet (R7/R21 recognised suffixes).
3. **Duplicates:** a rule that repeats the logic of an earlier rule on the same column (R19 duplicates R18) is marked
   `DUPLICATE` and is evaluated once.
4. **Priority:** reference look-ups (R1 BTS, R28 Operational Site List) run first. Pattern rules follow in
   configuration order. `derivation.priority_overrides` can change this.
5. **Value cleaning:** before matching, each value is Unicode-normalised. Invisible characters (zero-width spaces,
   byte-order marks, soft hyphens) are removed, and the value is trimmed and upper-cased. The original value in the
   output is never changed.
6. **Candidates:** every rule is evaluated for every record, and each match becomes a *candidate*.
   - A failed or empty reference look-up never blocks a pattern rule.
7. **Resolution** (business instruction, 23 Oct 2026):
   - **R1 is authoritative.** When the BTS look-up (R1) yields a valid T-number, it is used even if other rules
     disagree. Those rules are marked `OVERRIDDEN BY R1` in the Mapping Summary and noted as Info-level
     `RESOLVED_BY_PRIORITY` exceptions, and the Conflict Indicator stays `N`.
   - **Without R1, priority decides.** If R1 yields nothing (no match, blank or `NA`, or several T-numbers), the
     highest-priority other rule wins. The `VENDOR_SITE_CODE` rules come first (R2–R14, R30, R31), then the ALT rules
     (R15–R27). A T-number composed from an Operational Site List Site ID (R28) is used only when no pattern finds
     one. Disagreeing lower-priority rules are noted as `RESOLVED_BY_PRIORITY` (Info). To flag them as conflicts
     instead, set `derivation.flag_resolved_conflicts` to `true`.
   - **Consistent pairs.** `SITE ID` comes from the same rule as the selected `TNUMBER`, so the output never mixes
     values from two rules.
   - **Ambiguity is still flagged.** If one rule finds several values (for example, two T-numbers in one field, or
     several T-numbers for one code in the BTS data), the record is flagged, unless R1 overrides it.
   - **Strict matching** (sidebar toggle): disagreements that R1 doesn't settle are withheld instead of resolved by
     priority.
8. **Cross-record conflicts:** the same Vendor Site Code resolving to different values across records is flagged as a
   conflict.
9. **Unresolved values:**
   - When no T-number can be derived, `TNUMBER` is `NA` in the Master Database (`cannot be derived` in the Derivation Trace).
   - When no Site ID can be derived, `SITE ID` is left blank and flagged.
   - Site IDs never carry prefixes or suffixes (`/E`, `/ELEC`, `MTN`, `T`).
   - An all-zero number (`T0000`, `X000`) is treated as a placeholder and never becomes a T-number or Site ID.

| Rule kind | Example | TNUMBER | SITE ID |
| --- | --- | --- | --- |
| R1 BTS look-up | `VS-100` → BTS `T4321` | `T4321` | BTS `Site ID` if present, otherwise `4321` |
| R2/R15/R29 | `T6542` | `T6542` | `6542` |
| R3/R16 | `3133MTN` | `T3133` | `3133` |
| R4/R17 | `X8754` | – | `X8754` only if found in reference Site IDs, otherwise flagged `UNVERIFIED` |
| R5/R18 | `T8646/ELEC` | `T8646` | `8646` |
| R6/R20 | `T7386/E` (not `/ELEC`) | `T7386` | `7386` |
| R8/R22 | `ABC-T8102-RENT` | `T8102` | `8102`; several T-numbers in one field are flagged |
| R10/R23, R11/R24 | `4455MTN/S`, `4456MTN/E` | composed `T4455` | `4455` |
| R12/R25 | `MTN77881` | composed `T77881` | `77881` |
| R13/R26 | `5566-LEASE` | composed `T5566` | `5566` |
| R14/R27 | `0123` | `cannot be derived` (T123 is not a valid T-number) | `123` |
| R30 (business instruction 23 Oct 2026) | `T000-1234`, `T000/1234` (`T` + zeros + `-` or `/` + 4–5 digits, whole value) | `T1234` | `1234` |
| R31 (business instruction 23 Oct 2026) | `T590MTN` (`T` + 3–5 digits + `MTN`, whole value) | `T590` | `590` |
| R28 Operational Site List | Account Number = Vendor Site Code | composed from Site ID | Site ID |
| R9 | modifier | allows 4–5 digit T-numbers | |

---

## 5. GIS analysis

The **GIS Analysis** button (or *GIS analysis* in the sidebar) opens a map of the sites in the Operational Site List
Summary.

The page has two modes, chosen at the top:

**With T-number derivation** (linked to the master database):
- The map belongs to a **completed processing run**. Each run links every site to the master-database rows whose
  derived `SITE ID` equals the site's `Site ID`. Leading zeros are ignored, so `0123` matches `123`.
- Before any run has completed, this mode asks you to run the T-number & Site ID derivation first.
- The latest run is remembered across page refreshes for as long as the backend keeps it (`NCA_JOB_TTL_MINUTES`,
  default 60). After that, run again.

**Without T-number derivation** (`POST /api/gis`):
- Upload the Operational Site List Summary (required) and, optionally, a payment file. No rules are run.
- A payment row is linked to a site by its own `Site ID` column when it has a valid one; otherwise when its
  `VENDOR_SITE_CODE` / `Vendor Site` equals exactly one site's `Account Number`. Rows that match an Account Number
  listed under several Site IDs are not linked. The page reports how many rows were linked each way.
- The T-number shown comes from the payment file's own `T number` column, if it has one.
- Without a payment file, the map shows site details only.

**Using the map:**
- Click a site, on the map or in the list, to see:
  - its `Site ID`, `Site Name`, `Property Owner`, `Region`, T-number and coordinates, from the Operational Site List;
  - its payment rows from the master database: `Vendor Name`, `VENDOR_SITE_CODE`, `Payment Date` and
    `Payment Amount`.
- The column headers shown are the ones found in your source file.

**What the map needs:**
- **Coordinates:** latitude and longitude columns such as `Latitude` / `Longitude` or `GPS_DEC_LATITUDE` /
  `GPS_DEC_LONGITUDE` (all accepted names are in `columns.LATITUDE` / `columns.LONGITUDE` of
  `config/rule_config.json`), or one `Coordinates` column (`-26.2041, 28.0473`).
  - Decimal degrees (`-26.2041`, a decimal comma is also accepted) and degrees-minutes-seconds (`26°12'15"S`,
    `S 26 12 15`) are read.
  - If a sheet has several latitude columns (e.g. `GPS_LATITUDE` and `GPS_DEC_LATITUDE`), the decimal one is used.
  - Sites without coordinates are listed but not plotted, and the page names the coordinate columns it found.
- **Paid sites not in the site list** can't be plotted. They are listed as links, so their payments can still be
  opened.
- **Map background tiles** come from OpenStreetMap by default. Only the visible map area is requested; no site or
  payment data is sent. If public tiles aren't allowed, set `VITE_MAP_TILE_URL` in `.env.local` to a
  company-approved tile server. If tiles can't load, the sites are still plotted on a blank background.

---

## 6. Outputs

**Master workbook** (`master_database_<job>.xlsx`), headers frozen and filterable:

1. **Master Database**: one row per source row, in the final 64-column layout defined in
   `app/output/master_layout.py` (`MASTER_COLUMNS`). Each column has one of these sources:
   - **Derived:** `TNUMBER` and `SITE ID`. `TNUMBER` is `NA` where no T-number can be derived.
   - **Base payment data** (`Vendor Name`, `Vendor Site Code`, `Invoice Number` … `Historical years payments released
     in current year`): copied unchanged from the source column with the same header (case- and
     punctuation-insensitive; `INVOICE_NUM` and `Vendor Site` are also accepted). It is left blank when the source has
     no such column, and the Processing Summary lists those columns.
   - **Operational data** (`Site Status`, `Site Name`, `Site Owner`, `Latitude`, `Longitude`): taken from the
     Operational Site List Summary row whose `Site ID` equals the derived `SITE ID`, otherwise `NA`.
   - **Randomized / Unused:** synthetic demo values (South African banks with their universal branch codes,
     addresses, VAT and company registration numbers, lease dates and so on). They are generated deterministically:
     vendor-level fields from the vendor name, lease-level fields from the vendor site code. A vendor therefore keeps
     the same details on every row and in every run.
   - **Rules:** `Payment Type` is `Rental + Fixed` when the invoice number starts with `PN`, otherwise
     `Variable Electricity`. `Bank Account Name` is the `Vendor Name`.
2. **Derivation Trace**: `Source Row`, then the derived fields and the traceability fields `Original Vendor Site Code`,
   `Original VENDOR_SITE_CODE_ALT`, `Candidate T-number(s)`, `T-number Rule ID`, `Site ID Rule ID`,
   `T-number Derivation Source`, `Site ID Derivation Source`, `T-number Derivation Status`,
   `Site ID Derivation Status`, `Conflict Indicator` and `Exception Reason`. The derivation sources read
   `<dataset>: <file> | <field>`. Here `TNUMBER` keeps the internal text `cannot be derived`.
3. **Mapping Summary**: one row per rule match per record, showing:
   - source dataset, file, field, original value and matching key;
   - the derived values and rule ID;
   - the status (`SELECTED`, `SUPPORTING`, `CONFLICTING`, `AMBIGUOUS`, `INVALID`, `UNVERIFIED`).
4. **Exceptions**, by category:

   | Category | Meaning |
   | --- | --- |
   | `UNRESOLVED_TNUMBER`, `UNRESOLVED_SITE_ID` | No value could be established |
   | `MISSING_SOURCE_VALUE` | The record has no Vendor Site Code to derive from |
   | `MISSING_REFERENCE_DATA` | A reference dataset was not supplied, so its rules could not check this record (also listed once per rule) |
   | `INVALID_CANDIDATE` | A value was found but fails the approved T-number or Site ID format |
   | `MULTIPLE_CANDIDATE_IDENTIFIERS` | Several T-numbers appear in one field |
   | `AMBIGUOUS_REFERENCE_MAPPING` | The reference data maps the key to several different values |
   | `CONFLICTING_MAPPING` | Rules, or records with the same code, disagree |
   | `UNVERIFIED_IDENTIFIER` | An X-code was not found in the reference data |
   | `RULE_REQUIRES_CONFIRMATION` | A rule was not executed, pending a business decision |
   | `MISSING_COLUMN`, `OPTIONAL_SOURCE_NOT_USED`, `DATA_QUALITY` | File-level information |

5. **Processing Summary**:
   - row and file counts;
   - T-numbers derived, unresolved and conflicting, with the measured match rate and **derivations per rule ID**;
   - status counts, exception counts and rule execution counts;
   - reference statistics;
   - the rule configuration version, and the assumptions that need confirmation.
6. **Rule Audit**: for each rule, its ID, description, priority, records evaluated, matches, selections, exceptions
   and confirmation status.

**Derivation statuses:**

- `TNUMBER`: `MAPPED` (from reference data), `DERIVED` (from a pattern), `COMPOSED` ('T' + Site ID),
  `NOT_DERIVED` or `CONFLICT_WITHHELD`.
- `SITE ID`: `MAPPED`, `DERIVED`, `UNVERIFIED`, `UNRESOLVED` or `CONFLICT_WITHHELD`.

---

## 7. Security controls

- **Uploads:**
  - only `.xlsx`, `.xlsb`, `.xls` and `.csv` are accepted;
  - file contents must match their extension (magic bytes);
  - each file is limited to `NCA_MAX_FILE_SIZE_MB` and checked while streaming;
  - zip-bomb checks are applied to `.xlsx` and `.xlsb` files;
  - XML is parsed through `defusedxml`.
- **Formulas:** they are never evaluated. Workbooks are read with cached values only.
- **Formula injection in outputs:**
  - `.xlsx`: every text cell is written as a literal string, so `=…` is stored as text and never as a formula;
  - `.csv`: text starting with `= + - @` (other than plain numbers) is prefixed with `'`.
- **Filenames:** uploaded filenames are sanitised. Download filenames are generated by the server.
- **Job IDs:** these are random 128-bit values, validated by pattern.
- **Errors and logs:**
  - API errors never contain file-system paths or stack traces;
  - logs contain counts and job-ID prefixes only, never cell values.
- **No persistence:**
  - data stays in memory only, with a time-to-live and a cap on the number of jobs;
  - spooled upload temp files are closed immediately.
- **CORS:** restricted to `NCA_ALLOWED_ORIGINS`.

---

## 8. Items requiring business confirmation

These items appear in every run's *Processing Summary* and *Rule Audit*:

1. **R7 / R21 recognised suffixes:**
   - The approved rules name only `/ELEC` (R5) and `/E` (R6) as suffixes, and both already have their own rules.
   - R7 and R21 need the explicit list of *other* approved suffixes or delimiters (for example `/S` or `-RENT`).
   - Until that list is provided, they are not executed, so text is never stripped arbitrarily.
   - Codes with a T-number followed by other text are still derived by the embedded rules R8 and R22.
   - Once approved, add the suffixes as regex fragments to `recognised_suffixes.values`. R7 and R21 then run with no
     other change.
2. **T-number composition:**
   - For Site-ID-only rules (R10–R13, R23–R26, R28), `TNUMBER` is composed as `T` + Site ID, following the
     convention in R3.
   - It is only composed when the result passes the T-number format.
   - To switch this off, set `derivation.compose_tnumber_from_site_id` to `false`.
3. **R9 scope:** 4–5 digit T-numbers are applied to every T-number rule.
4. **R13 vs R14 overlap:** values that start with `0` are handled by R14 (leading zero), not by R13.
5. **R4 / R17 X-codes:**
   - The X-code is read from the start of the value; trailing text is allowed, so `X100323 Zuikerbolsche TX` gives
     `X100323`.
   - **Business instruction (22 Oct 2026):** an X-code is mapped to both `TNUMBER` and `SITE ID` (the complete
     code, e.g. `X100323`).
   - `VENDOR_SITE_CODE` is checked first (R4), then `VENDOR_SITE_CODE_ALT` (R17). A T-number found in the code still
     takes precedence.
   - An X-code that is not in the reference data is still mapped, but it gets an Info-level `UNVERIFIED_IDENTIFIER`
     note for audit.
   - Settings in `x_codes`:
     - `accept_without_reference: false` restores reference-only validation, where unverified codes are flagged
       instead of mapped;
     - `map_to_tnumber: false` limits X-codes to `SITE ID`.
6. **Placeholder values:** reference cells containing `NA`, `N/A`, `#N/A`, `NULL`, `NONE`, `-` or `--` are treated
   as blank (`missing_value_markers`).
7. **Paired values:** when the code and the ALT disagree and no reference dataset gives a Site ID, `SITE ID` is
   taken from the same rule as the selected `TNUMBER`, and the record is flagged as a conflict.
8. **R29 / Latest Payment Data:** R29 is applied when the source file has a `Vendor Site` column. Latest Payment Data
   uploaded as a supporting file is recorded as *not used*, because no join key to the source records has been
   confirmed.
9. **R1 Site ID:** R1's description says the T-number is retrieved "as the Site ID". The engine uses the BTS
   `Site ID` column when present, and otherwise the numeric part of the T-number.

---

## 9. Project layout

```text
backend/
├── app/
│   ├── main.py              FastAPI app, CORS, error handlers
│   ├── config.py            Settings (NCA_* environment variables) and rule-config loader
│   ├── api/routes.py        REST endpoints, streaming upload limits
│   ├── core/                Errors, text normalisation
│   ├── db/                  Database engine, sessions and declarative base (section 10)
│   ├── inventory/           Network inventory data model, specification validation, reference data loader (section 11)
│   │   ├── api.py           Read-only Site & Infrastructure Explorer endpoints (section 13)
│   │   └── importer/        Workbook import: reading, value parsing, reconciliation, reports (section 12)
│   ├── ingest/              Safe file reading, header and worksheet detection, column matching, input validation
│   ├── rules/               Rule kinds and the loader for the approved rule configuration
│   ├── derivation/          Identifier formats, reference indexes, derivation engine
│   ├── output/writer.py     Master workbook, mapping and exception reports
│   └── services/            Pipeline orchestration, in-memory job store
├── config/rule_config.json  Column aliases, file roles, identifier formats, patterns, priorities
├── config/seed/             Inventory reference data: equipment types and their attribute definitions
├── config/import/           Import profiles: which workbooks, worksheets and columns to read, and the vocabulary
├── migrations/              Alembic migration scripts (section 10)
├── alembic.ini              Alembic configuration
├── data/                    Local SQLite database and import reports (ignored by Git)
├── samples/synthetic.py     Synthetic sample data generator
├── tests/                   pytest suite
├── requirements.txt
└── .env.example
```

---

## 10. Database

A persistent database is available for modules that need stored data. The existing workflows (master data, site
benchmark, invoice validation, data analytics) do not use it: they still keep uploads and results in memory only.

- **Stack:** SQLAlchemy 2.0 (`app/db/`) with Alembic migrations (`migrations/`).
- **Default:** a local SQLite file, `backend\data\knot.db`. The folder is ignored by Git and is not served by the API.
- **Configuration:** set `KNOT_DATABASE_URL` in `backend\.env` or the environment to use another database (see
  `.env.example`). A relative SQLite path is resolved against the `backend` folder. For PostgreSQL, install a driver
  first (`python -m pip install "psycopg[binary]"`) and use `postgresql+psycopg://…`. Never commit credentials.
- **Schema:** tables are created and changed only by migrations. Starting the server never creates or alters the
  database; it only checks that the URL is well formed.

### Storage locations

Every path that holds real data is a setting, read from `backend\.env` (ignored by Git) or the environment. Nothing is
hardcoded, so the same code runs on another machine with a different `.env`. Relative paths are resolved against the
`backend` folder; absolute paths use forward slashes.

| Setting | Purpose | Default when unset |
|---|---|---|
| `KNOT_DATABASE_URL` | The database (application, Alembic, importers) | `data\knot.db` |
| `KNOT_REPORT_DIR` | Import reports (contain operator records) | `data\import_reports` |
| `KNOT_BACKUP_DIR` | Verified backups | `data\backups` |
| `KNOT_REHEARSAL_DIR` | Working copies for rehearsing a migration or import | `data\rehearsal` |
| `KNOT_SOURCE_DIR` | Default `--source-dir` of the inventory import | none: pass the argument |
| `KNOT_IMPORT_PROFILE` | Default `--profile` of the inventory import | the generic example |
| `KNOT_MAINTENANCE_SOURCE` | Default `--source` of the maintenance import | none: pass the argument |

For real data, keep the database, backups, rehearsal copies and source files outside the repository and outside any
synchronised folder (OneDrive and similar tools can lock or corrupt a SQLite file). For example, with `<data-root>`
standing for an absolute folder such as `D:/path/to/knot`:

```ini
KNOT_DATABASE_URL=sqlite:///<data-root>/data/knot.db
KNOT_REPORT_DIR=<data-root>/data/import_reports
KNOT_BACKUP_DIR=<data-root>/backups
KNOT_REHEARSAL_DIR=<data-root>/rehearsal
KNOT_SOURCE_DIR=<data-root>/source files
KNOT_MAINTENANCE_SOURCE=<data-root>/data/<dataset>.sqlite
```

The server logs the active database at start-up (`Database: sqlite:///…`): check it after changing `.env`. None of
these folders is served by the API. The test suite never uses them: `tests/conftest.py` points every setting at a
temporary folder.

### Backup, rehearsal and rollback

```powershell
python -m app.db.backup --label pre-0004     # verified backup in KNOT_BACKUP_DIR, with a .sha256 file beside it
python -m app.db.backup --rehearsal          # verified working copy in KNOT_REHEARSAL_DIR
```

The database is only read; the copy is checked for integrity, foreign keys and row counts against the original, and
an existing file is never overwritten. To rehearse a migration or import, run it against the working copy for that
session only, with the reports beside it:

```powershell
$env:KNOT_DATABASE_URL = "sqlite:///<rehearsal-folder>/<copy>.db"
$env:KNOT_REPORT_DIR = "<rehearsal-folder>/reports"
python -m alembic upgrade head
Remove-Item Env:KNOT_DATABASE_URL, Env:KNOT_REPORT_DIR      # back to the database in .env
```

To roll back, stop the server, check the backup against its `.sha256` file and copy it over the database file.

### Migrations

Run these from the `backend` folder with the virtual environment active:

```powershell
python -m alembic upgrade head                            # create or update the schema
python -m alembic current                                 # show the applied revision
python -m alembic history                                 # list revisions
python -m alembic downgrade -1                            # undo the latest revision (base = undo all)
python -m alembic revision --autogenerate -m "message"    # new revision from model changes; review before committing
python -m alembic upgrade head --sql                      # print the SQL without connecting
```

In code, a FastAPI endpoint receives a session with `db: Session = Depends(get_db)` (rolled back on error, always
closed, committed explicitly with `db.commit()`). Scripts and background jobs use `with session_scope() as db:`.
Models inherit from `app.db.Base` and their module is imported in `migrations/env.py`.

---

## 11. Network inventory data model

The inventory tables are defined in `app/inventory/models.py` and created by migrations `0002` and `0003`. Nothing in the API or
the front end uses them yet.

| Table | Holds | Unique within |
| --- | --- | --- |
| `operators` | Telecom operators: `code`, `name` | `code` |
| `regions` | An operator's regions | operator + `name` |
| `sites` | Sites: Site ID (`site_code`), name, type, structure, coordinates, address, status, optional `t_number` | operator + `site_key` |
| `site_technologies` | Technologies present at a site (2G, 3G, 4G, 5G …) | site + technology |
| `infrastructure_categories` | Active, Passive, Power & Environmental (inserted by the migration) | `code` |
| `equipment_types` | Configurable equipment types, each in one category | `code` |
| `equipment_type_attributes` | The technical attributes of an equipment type: key, type, unit, limits, choices | equipment type + `key` |
| `assets` | Equipment at a site: identifier, type, manufacturer, model, serial, install date, status, condition, `specs` | site + `asset_code` |
| `asset_technologies` | Technologies an asset serves | asset + technology |

- **Site ID:** `site_code` keeps the ID as written. `site_key` is its matching form (upper case, no spaces, numeric IDs
  without leading zeros), the same rule the Site Benchmark uses, so `0123` and `123` are one site.
- **Technical specifications:** `assets.specs` is a JSON object keyed by the attribute keys of the asset's equipment
  type, each value in the unit the attribute defines. Values are checked on every save (unknown keys, types, limits
  and choices). A missing key means *not known*.
- **Unknown is not absent:** optional columns stay empty when the source has no value, and statuses default to
  `unknown`.
- **Traceability:** `sites` and `assets` have `source_file`, `source_sheet` and `source_row` for imported records,
  and `source_values` with the source cells as written.
- **Coordinates:** `source_latitude` / `source_longitude` keep the values as supplied. `latitude` / `longitude` hold
  only validated values, and `coordinate_status` says whether they are `original`, `corrected` (exchanged) or
  `needs_confirmation` (none used).
- **Verified records:** `is_verified` marks a site or asset a person has confirmed. An import never changes a value
  such a record holds.
- **Import history:** `import_batches` has one row per import run (files, checksums, counts, outcome).
  `import_issues` is the reconciliation and exception queue: every source row or value that was held or not applied
  as written, with its worksheet row and original values.

Equipment types and their attributes are reference data in `config/seed/inventory_reference.json`. Load or refresh
them after migrating (safe to repeat; nothing is deleted):

```powershell
python -m alembic upgrade head
python -m app.inventory.seed
```

---

## 12. Network inventory import

`app/inventory/importer/` loads an operator's inventory workbooks into the inventory tables. It runs only when
started from the command line; the server never imports anything.

```powershell
python -m alembic upgrade head
python -m app.inventory.seed
python -m app.inventory.importer --source-dir "C:\path\to\workbooks" --profile config\import\<operator>.json --dry-run   # trial run: reports only
python -m app.inventory.importer --source-dir "C:\path\to\workbooks" --profile config\import\<operator>.json             # import and save
python -m app.inventory.importer --source-dir "C:\path\to\workbooks" --profile config\import\<operator>.json --force     # repeat an import already done
```

- **Profile:** a JSON file in `config/import/` names the workbooks, worksheets and columns, the country extent
  used to validate coordinates, and the vocabulary (accepted spellings of manufacturers and of words such as "nil").
  `example_inventory.json` is the generic example, used by default and by the tests. An operator's own profile is
  a copy of it passed with `--profile`; every other file in that folder is ignored by Git. A profile holds no site
  or equipment records.
- **Source files** are read once, never written, and identified by SHA-256 checksum. Importing the same files with
  the same profile again is refused unless `--force` is given; a repeat updates records in place and creates no
  duplicates.
- **Sites** are keyed by Site ID. A row with no Site ID, or whose ID is used by another row (also when they differ only
  by leading zeros), is held for review and not loaded. Sites are never merged.
- **Equipment rows** are linked to a site only when the site name matches exactly, ignoring case, spaces and
  punctuation. Close, ambiguous and unmatched names are held with their candidate sites. Rows that describe the same
  site load once when they agree and are held when they differ.
- **Assets** are created only where the source supports that the equipment exists, and a field is filled only when
  the source states it. A blank cell is "not known". An explicit "none" is recorded in the site's
  `attributes.reported_absent`.
- **Protection of existing data:** a blank source value never replaces a stored value, and a verified record keeps
  every value it holds (the difference is reported).
- **Reports** are written to `KNOT_REPORT_DIR` (default `data\import_reports\`, ignored by Git; `--report-dir` to change): `import_summary.md`,
  `site_reconciliation.csv`, `data_quality_exceptions.csv` and `gps_validation.csv`. They contain operator records
  and must not be committed. The console shows counts only.
- **Issues** have a severity: `review` (a row was held or a value left out until someone decides) or `notice` (a
  documented rule was applied, for example exchanged coordinates). A decision recorded in `status` survives later
  imports; an open issue that a later import no longer finds is closed automatically.

---

## 13. Site & Infrastructure Explorer

Read-only endpoints under `/api/inventory` (`app/inventory/api.py`) serve the stored inventory to the React pages in
`src/inventory/` (Network Overview, Site Repository, Equipment Register, Data Quality). They use the same database session handling as
the rest of the application and never write.

| Endpoint | Returns |
| --- | --- |
| `GET /api/inventory/overview` | Totals and distributions: sites, assets, technologies, categories, equipment types, coordinates, open issues; also regions, manufacturers, site types, power sources, maintenance zones, antennas as reported and equipment coverage (sites holding each type) |
| `GET /api/inventory/options` | Values for the filters: regions, technologies, site types, structure types, power sources, maintenance zones, manufacturers, categories, issue codes |
| `GET /api/inventory/sites` | One page of sites. `q` searches Site ID and site name; filters `region`, `technology`, `site_type`, `structure_type`, `has_equipment`, `verified`, `coordinate_status`; `sort`, `order`, `page`, `page_size` (at most 100) |
| `GET /api/inventory/map` | Every site that matches the site filters and has usable coordinates, as light points for the network map (not paged); sites without coordinates are counted in `not_mapped` |
| `GET /api/inventory/assets` | Equipment register: one page of assets across all sites. `q` searches Site ID, site name, manufacturer, model and asset code; filters `category`, `equipment_type`, `manufacturer`, `region`, `status`, `has_manufacturer`, `has_specifications`; `sort`, `order`, `page`, `page_size` |
| `GET /api/inventory/sites/{site_id}` | One site: details, technologies, coordinates (used and as supplied), category and equipment-type summary, previous and next site in Site ID order, source, open issues |
| `GET /api/inventory/sites/{site_id}/assets` | That site's equipment, optionally for one `category` (`active`, `passive`, `power_environmental`) |
| `GET /api/inventory/assets/{asset_id}` | One asset with every specification attribute its equipment type defines (`value` is null when not in the source) |
| `GET /api/inventory/issues` | One page of import issues; `severity` is `review` (needs a decision) or `notice`; `status`, `code`, `site_id`, `region`, `q` |
| `GET /api/inventory/data-quality` | Unverified records, coordinate status, missing equipment information by type, source limitations, and open issues by code, area and region |

- **Paging:** lists are paged, filtered and searched in the database. The browser holds one page at a time.
- **Unknown values** are returned as `null` (an `unknown` status or condition too) and shown as "Not available in
  source". Nothing is filled in.
- **Errors:** an unknown site, asset, category or operator returns 404; a malformed identifier or parameter returns
  422; a database without the inventory tables returns 503.
- **Not served:** the database file, source workbooks, import profiles and import reports are not reachable through
  the API. There are no write endpoints and no authentication in this phase.
- `operator` (an operator code) narrows `overview`, `options`, `sites`, `map`, `assets`, `issues` and `data-quality`
  to one operator.
- **Site filters and sorting:** `sites` and `map` also take `power_source` and `maintenance_zone` (compared without
  regard to case); `sites` sorts by `site_id`, `name`, `region`, `locality`, `site_type`, `antennas` or `assets`.
- **Actual records only:** every figure, list and map point counts actual assets. Generated demonstration assets
  (`assets.is_synthetic`) are never included, and nothing is shown as verified unless it is.
- **Installation year:** an asset returns `installation_year` from its installation date, or from the year the source
  states on its own when there is no date. It is null when the source gives neither.
- **Fields the source does not state** are left out of the detail pages and named once underneath ("Not stated in the
  source"), so the limitation is disclosed without repeating an empty row for every field.
- **Demonstration reference date:** `KNOT_DEMO_REFERENCE_DATE` (default `2026-12-10`) is the date demonstration
  figures are measured against, instead of the machine's current date.

## 14. Network maintenance data (Phase 2.5)

Migration `0004` adds the maintenance tables (`app/maintenance/models.py`): checklist templates and items, maintenance
policies, frequency references, technicians, managers, schedules, work orders, inspection runs and results, defects,
corrective actions, evidence records, manager approvals, maintenance reports and manual entries. It also adds
`assets.is_synthetic`. Nothing existing is dropped, rebuilt or changed.

**Synthetic records.** Every maintenance table and `assets` carry `is_synthetic`. A synthetic record is generated
demonstration data: it is never actual maintenance, a real defect, real evidence or a real approval.

- Inventory figures (overview, map, distributions, data quality) and inventory import reports count actual assets
  only. The equipment register, a site's equipment list and equipment details also show synthetic assets, each
  marked "Demonstration – Not Verified" and counted in no total (see section 15).
- `app.maintenance.kpis.maintenance_kpis()` computes its figures from actual records only. With
  `include_synthetic=True` the synthetic records are returned beside them, as counts by status, never added in.
- A synthetic asset keeps its illustrative manufacturer, model family and installation date in `source_values`;
  the `manufacturer`, `model`, `serial_number` and `installed_on` columns stay empty.
- Statuses are stored as the source states them (for example `COMPLETED_DEMO`); the loader never promotes one.

**Loading a dataset.** Back the database up first, then from the `backend` folder:

```
python -m alembic upgrade head
python -m app.maintenance.importer --source "C:\path\to\dataset.sqlite" --dry-run
python -m app.maintenance.importer --source "C:\path\to\dataset.sqlite"
```

The dataset is opened read-only. Sites are matched on the Site ID and are never created or changed. The load is one
transaction and is validated before it is saved (integrity, foreign keys, orphans, duplicates, synthetic segregation,
and a checksum proving the inventory rows are unchanged); any failure saves nothing. Records already present are left
as stored, so a repeat adds nothing; loading the same file again is refused unless `--force` is given. Rejected
records are listed with their reason in `rejected_records.csv` beside the summary in the report folder (`KNOT_REPORT_DIR`). `--source` defaults to `KNOT_MAINTENANCE_SOURCE`.
Exit codes: 0 done, 1 failed, 2 database not migrated, 3 already loaded.

The API and screens that work on these records are described in section 15.

---

## 15. Maintenance Management and governance

Migration `0005_maintenance_workflows` is additive: it creates `app_users`, `audit_events`,
`work_order_assignments`, `evidence_files` and `asset_match_candidates`, and adds nullable or defaulted columns to
the maintenance tables (frequency, due and completion dates, descriptions, checklist versions and effective dates,
defect ownership and closure, approval submission and rejection reason). No table or column is dropped or rebuilt.

**After migrating**, seed the users and the duplicate-resolution records. Both steps add rows only and a second run
adds nothing. Back the database up first (section 10) and try it on a rehearsal copy:

```
python -m alembic upgrade head
python -m app.maintenance.consolidate            # dry run: prints what would be added
python -m app.maintenance.consolidate --apply
```

- One administrator is created, plus one user per manager and per technician already in the database.
- Every synthetic asset is compared with the actual assets of its site. A pair that shares the site and the
  equipment type is recorded as `possible_duplicate`; an asset with nothing to compare is
  `insufficient_information`; identical actual records from one source row that states several units are
  `confirmed_distinct`. **Nothing is merged or relinked.** A pair becomes `confirmed_duplicate` only through a review
  that names identifying evidence (verified asset identifier, serial number, physical verification or source
  document).

**One data model, with provenance.** Inventory and maintenance use the same `sites` and `assets`. Every response
states where a record comes from:

| Value | Meaning |
| --- | --- |
| `source_inventory` | Asset imported from the operator's source files |
| `demonstration` | Synthetic asset or maintenance record (`is_synthetic`). Shown as "Demonstration – Not Verified", never counted as inventory or as the operator's maintenance history |
| `operational` | Maintenance record created in the application on a source inventory asset |
| `reference` | Checklist or frequency reference: says what to inspect, is not a record of an inspection |

A record created in the application takes its provenance from its asset: work on a demonstration asset stays a
demonstration record. Lists and dashboards return a `composition` (operational and demonstration counts) and a
`disclosure` text whenever demonstration records are included. `record_type` filters on it. The canonical asset
reference is `asset_ref`: `<OPERATOR>-<site id>-<asset code>` for source assets, the generated code for
demonstration assets.

**Users and roles.** The acting user is named by the `X-KNOT-User` request header (an `app_users` id, chosen in
the application from a list). This identifies who made a change for the audit history. **It is not authentication**:
anyone who can reach the API can name any user. Put real authentication in front of the API before any use outside a
demonstration; `app/maintenance/access.py` (`current_user`, `require`) is the single place to replace.

| Role | May |
| --- | --- |
| technician | Start, inspect and submit work orders assigned to them; raise defects and corrective actions on that work; upload evidence |
| manager | Everything a technician's work needs, plus: plan and cancel schedules, approve policies, raise, assign and cancel work orders, decide submitted work, verify corrective actions, update defects, resolve import issues |
| administrator | Everything, plus: checklists and versions, technicians and users, duplicate reviews, corrections to asset records |

Without the header every `GET` works and every change returns 401; the wrong role returns 403; an action that the
current state does not allow returns 409. Every change writes an `audit_events` row (user, role, before, after,
comment) in the same transaction.

**Endpoints** (`app/maintenance/api.py` reads, `workflow.py` changes, `reports.py`, `governance.py`). Lists take
`page`, `page_size` (at most 100), `sort`, `order`, `q`, `region`, `equipment_type`, `site_id`, `asset_id`,
`record_type`. Changes are `POST`.

| Area | Endpoints under `/api/maintenance` |
| --- | --- |
| Reference | `GET /users`, `/options`, `/audit`; `POST /users` |
| Dashboard | `GET /dashboard` (filters `date_from`, `date_to`, region, equipment type, record type) |
| Policies | `GET /policies`; `POST /policies/{id}/update` (frequency, lead days, draft / approved / retired) |
| Schedules | `GET /schedules`, `/schedules/{id}`; `POST /schedules`, `/schedules/{id}/update`, `/cancel`, `/work-order`, `/schedules/generate` |
| Work orders | `GET /work-orders`, `/work-orders/{id}`; `POST /work-orders`, `/work-orders/{id}/assign`, `/start`, `/inspection`, `/submit`, `/decision`, `/cancel` |
| Inspections | `GET /inspections` |
| Checklists | `GET /checklists`, `/checklists/{id}`; `POST /checklists`, `/checklists/{id}/update`, `/items`, `/new-version`, `/checklist-items/{id}/update` |
| Defects | `GET /defects`, `/defects/{id}`; `POST /defects`, `/defects/{id}/update` |
| Corrective actions | `GET /corrective-actions`; `POST /corrective-actions`, `/corrective-actions/{id}/update`, `/verify` |
| Approvals | `GET /approvals` (pending by default) |
| Technicians | `GET /technicians`, `/technicians/{id}`; `POST /technicians`, `/technicians/{id}/update` |
| Site and asset | `GET /sites/{id}/summary`, `/assets/{id}/summary` |
| Evidence | `POST /evidence` (multipart), `GET /evidence/{id}/file` |
| Reports | `GET /reports`, `/reports/{kind}` (preview), `/reports/{kind}/download` (Excel) |

Under `/api/governance`: `GET /match-candidates`, `POST /match-candidates/{id}/review`,
`POST /issues/{id}/resolve`, `POST /assets/{id}/correct`, `GET /assets/{id}/history`.

**Workflow.** A work order moves `open → assigned → in_progress → pending_approval → approved`, or to `rework`
(returned, then started and submitted again), `rejected` or `cancelled`. Submitting needs a result for every
mandatory check, a value for every measurement and an observation on every failed check. A submitted inspection is
not an approval: only a manager's decision approves, and returning or rejecting needs a reason. Approval completes
the schedule and makes the report final. Statuses of imported records are stored as the dataset states them (for
example `COMPLETED_PENDING_APPROVAL`) and are read as workflow states; the first change in the application writes
the workflow state and keeps the original in the audit history. No imported record is altered in bulk.

Work orders are generated automatically (`/schedules/generate`) only for schedules whose equipment type has an
**approved** policy. Policies in a loaded dataset are drafts, so nothing is generated until a manager approves one.

**Reference date.** Overdue and upcoming are measured against `KNOT_DEMO_REFERENCE_DATE`, a fixed date (default
2026-12-10) so that a demonstration shows the same figures every day. It does not follow the calendar: operational
use needs this setting replaced by the current date.

**Evidence files.** Uploads are stored in `KNOT_EVIDENCE_DIR` (default `backend/data/evidence`, which Git ignores)
under a generated name. JPEG, PNG, WebP and PDF are accepted, checked by content as well as by extension, up to
`KNOT_MAX_EVIDENCE_MB` (default 10). Files are served by record id only; the storage name and folder are never
returned. A placeholder row from a loaded dataset is always reported as a placeholder, never as a file. Include the
evidence folder in backups: the database holds the file's SHA-256, not its content.

**Corrections to asset records.** An administrator may record manufacturer, model, serial number, installation
date, status and condition on a source inventory asset, with a reason and the source of the information. The
imported `source_values` are kept, the change is audited, and the asset is not marked verified. Demonstration assets
cannot be corrected.

**Reports.** Site, equipment, region, work order status, preventive maintenance compliance, overdue maintenance,
defect register, corrective action tracker, technician performance, inspection results and approval status. The
Excel file states the reference date, any region filter and the demonstration disclosure. There is no server-side
PDF; the report page prints to PDF from the browser.

**Front end.** `src/maintenance/` holds the ten pages of the Maintenance Management navigation group, the acting
user selector, and the panels the inventory pages use (site and asset maintenance, duplicate review, issue
resolution, asset corrections). `maintenanceApi.js` is its only caller of the API; a test checks that every
endpoint above is used by it and that it calls nothing else.

**Adding another operator.** Sites, regions, technicians, managers, policies and users carry `operator_id`; asset
references and Site IDs are unique within an operator, so records of two operators are never matched to each other.
Load the operator's inventory with its own import profile (section 12), then its maintenance dataset (section 14),
then run `consolidate`. Checklists and frequency references are shared reference content.

**Rollback.** Restore the backup taken before the migration (section 10) and remove evidence files uploaded since.
`alembic downgrade 0004` drops the five tables and the added columns, and with them every change recorded in the
application, so it is a last resort.

## 16. Site maintenance reports and Site Maintenance 360

A site report covers exactly one site. It is built from the site's own records through their stored relationships
(site → equipment record → schedule → work order → inspection → checklist result → defect → corrective action →
approval); nothing is associated by a resemblance of identifiers.

| Request | Purpose |
|---|---|
| `GET /api/maintenance/site-reports` | The report types and reporting periods that can be chosen |
| `GET /api/maintenance/site-reports/{site_id}` | The report as data: the on-screen preview and Site Maintenance 360 |
| `POST /api/maintenance/site-reports/{site_id}/pdf` | The report as a PDF document (`kind`, `period`, `date_from`, `date_to`) |

Report types (`kind`): `complete`, `preventive`, `work_orders`, `inspections`, `defects`, `equipment`, `approvals`
and `last` (the latest recorded maintenance activity only). Periods (`period`): `all`, `30d`, `90d`, `6m`, `12m`
and `custom` (both dates required, start not after end). Periods are measured back from `KNOT_DEMO_REFERENCE_DATE`.

Rules the report keeps:

- Missing values print as "Not recorded"; nothing is filled in.
- Work awaiting a manager's decision is reported as pending, never as approved or completed.
- An evidence placeholder holds no file and is counted apart from uploaded evidence. Only uploaded images are embedded.
- Checklist templates, policies and frequency references are reference content and are not counted as maintenance.
- A site with no maintenance activity gets a stated message; no record is made up.
- Records from the demonstration dataset are named in one neutral source note.
- No map image is printed (no map source is available offline); the coordinates are printed.
- Each generated PDF is recorded in the audit history (entity `site`, action `report_generated`) with its reference
  `KNOT-SMR-<site id>-<date>-<time>`. The document itself is not stored.

The PDF is produced with `reportlab` (see `requirements.txt`; install with `pip install -r requirements.txt`).
The code is in `app/maintenance/site_report.py` (data) and `app/maintenance/site_report_pdf.py` (layout).

In the application: **Maintenance Reports** holds the site report (site, type, period, preview, Generate PDF, Last
Maintenance Report) and the network-wide Excel reports. **Site Maintenance 360** shows one site's equipment,
schedule, work orders, inspections, defects, corrective actions and approvals on one page, and opens from the
Preventive Maintenance workspace, Site Details and Maintenance Reports.
