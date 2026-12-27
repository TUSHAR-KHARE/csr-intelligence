<p align="center"><img src="src/web/static/CSR-Intelligence-logo.png" alt="CSR Intelligence logo" width="240"></p>

# CSR Intelligence

**Data Analytics | Supply Chain Analytics | Local Python application**

Turn CSR delivery spreadsheets into traceable operational analysis: validate records, understand delivery performance and produce consistent management reports.

This independent portfolio project demonstrates cleaning, analytical modelling, visualization and report engineering. It is not an official Tata Consumer Products product or endorsement. Company-wide adoption, production deployment and verified business savings are not claimed. All demonstrations use invented synthetic data.

## Business problem and objectives

Delivery spreadsheets can contain inconsistent names, missing arrival dates, unreliable formula caches and quantities that cannot safely enter totals. CSR Intelligence preserves source evidence, explains exclusions and separates operational status from timeliness. The objective is a consistent view of volumes, outstanding work and turnaround performance, using the same accepted analytical selection across dashboard and reports.

## Key features

- CSV/XLSX upload with schema, encoding, archive and resource validation.
- Twelve KPIs, seven charts and seven filters, including Billing Date boundaries.
- Apply/reset filters, Top N charts, searchable/paged records and fullscreen chart views.
- Source traceability, missing/invalid-value diagnostics and provisional results.
- PDF management summary, four-sheet Excel with seven editable charts, and full-resolution dashboard PNG.
- Canonical 72-record synthetic demo with downloadable CSV and XLSX samples.
- Light/dark themes and responsive layouts.
- Independent live-tab analyses and transactional replacements; failed replacements preserve accepted reports.

## Dashboard walkthrough

### Welcome and sample downloads

![Welcome screen and sample controls](docs/images/welcome.png)

### Light theme analytical overview

![Synthetic dashboard in light theme](docs/images/dashboard-light.png)

### Dark theme analytical overview

![Synthetic dashboard in dark theme](docs/images/dashboard-dark.png)

### Uploaded report with applied filters

![Synthetic XLSX report filtered to Pending](docs/images/uploaded-filtered.png)

These are page-only local browser captures, with invented data and no desktop or browser account information.

## Technology stack

| Layer | Technologies |
|---|---|
| Data and analytics | Python, OpenPyXL, NumPy, Pandas; Decimal analytical values |
| Web interface | Flask, HTML/CSS, vanilla JavaScript, SVG |
| Reporting | OpenPyXL, Matplotlib, ReportLab, Pillow |
| Verification | pytest, Node.js lifecycle tests, installed Chrome/Edge via DevTools; optional PDF verification libraries |

## Analytical methodology

Billing Date starts turnaround analysis; DB Delivery Date is actual-arrival evidence. Original Delivery Date is preserved and excluded from date calculations. Formulas are not executed: expressions, caches and unresolved cases remain distinguishable. Validation does not silently invent values or discard problematic source rows.

Only eligible positive finite quantities enter MT totals. Record measures use their own eligibility and disclose missing/invalid evidence. TAT averages use a matched completed-record cohort. Distributor names match by whitespace and case normalization: identical normalized names group multiple codes, codes remain traceable, different spellings are not fuzzy-merged and missing names remain unidentified.

Python is authoritative for metrics and chart datasets. Pending filter choices affect analysis only after Apply. Exports preserve source identity, original validation cutoff, applied filters and chart options. Rounding is presentation-only; exact-value traceability remains where supported.

## KPI definitions

| KPI | Definition |
|---|---|
| Total MT | Sum of eligible positive finite quantities; every source row retained. |
| Delivered MT | Eligible MT classified Delivered. |
| Pending MT | Eligible MT classified Pending (not dispatched). |
| In Transit MT | Eligible MT classified In Transit (dispatch evidence, no actual arrival). |
| Outstanding MT percentage | (Pending MT + In Transit MT) / Total MT x 100; unavailable with zero denominator or unresolved status MT. Inclusive limit 10%. |
| On-time delivery records | Completed records with reliable delay <= 0. |
| Delayed delivery records | Completed records with reliable delay > 0; no monthly threshold. |
| On-time delivery rate | On-time records / completed records with reliable timeliness x 100. |
| Average Standard TAT | Equal-weight mean stored Standard TAT in matched completed cohort. |
| Average Actual TAT | Equal-weight mean actual TAT in the same matched completed cohort. |
| Total unique vehicles | Distinct normalized valid vehicle identifiers. |
| Total distributors | Distinct whitespace/case-normalized Ship to Party Names; codes retained, no fuzzy matching. |

Charts cover delivery status, delivery performance, matched TAT, daily billing, distributors, cities and transporters. Coverage/exclusion counts are diagnostics, not extra KPIs.

## Architecture

```mermaid
flowchart LR
    A[CSV or XLSX] --> B[Flask guards and bounded intake]
    B --> C[Isolated parser subprocess]
    C --> D[Source provenance and validation]
    D --> E[Authoritative analytics engine]
    E --> F[Owner-scoped disposable cache]
    F --> G[Dashboard and applied filters]
    F --> H[Accepted export snapshot]
    H --> I[PDF / Excel / PNG]
```

See the [code guide](docs/PROJECT-CODE-GUIDE.md) for module responsibilities and trust boundaries. Private upload spools are temporary; the server does not permanently store generated reports.

## Installation and local usage

Verified on Windows with Python 3.12. From this project directory in PowerShell, create an isolated environment:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m src.web --port 5000
```

Open **http://127.0.0.1:5000/**. Explore demo, or select a CSV/XLSX and choose Upload report. Apply filters to accept selections, then choose a format in Download. Reset Data returns to welcome after confirmation.

For optional PDF verification tests, install pypdf (see [third-party notices](THIRD-PARTY-NOTICES.md)):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

The complete suite also expects Node.js on PATH for its lifecycle wrappers. Optional browser checks need an existing Chrome/Edge installation, running app and Node.js with built-in WebSocket support (Node 22+). CSR_PREVIEW_URL and CSR_CHROME select a local preview/browser path. No browser is automatically installed.

Publication smoke tests used the existing Windows virtual environment, not a clean reinstall. Requirement files are not a fully locked deployment environment. A new dependency resolution should be verified; retained development results are not represented as freshly repeated full-suite results.

## Synthetic samples

Download CSV or Excel from the welcome screen and re-upload it. Both represent the same 72 records with status/timeliness variation, missing evidence, invalid quantity exclusions and multiple distributor codes. The smaller [phase1-example.csv](data/synthetic/phase1-example.csv) is an independently synthetic foundation example with a different scope. No additional dataset is needed.

Never add actual company records, identifiers, private reports, credentials or environment/log files. Only theme preference persists: fresh visits do not restore uploaded reports.

## Known limitations

- Local Windows operation is verified. The opt-in [Render deployment configuration](docs/RENDER-DEPLOYMENT.md) requires live build/startup verification; Linux/cloud resource qualification was not performed.
- One file per submission; no merging, permanent history, login or five-job asynchronous queue. Existing safe-busy behavior and upload/resource limits apply, including the 5 MiB file limit.
- Original cutoff is preserved during recovery. Unsupported/unresolved evidence is disclosed, not silently repaired.
- Excel/chart precision follows spreadsheet floating-point limits. PDF/PNG have bounded glyph/category/layout support and can safely reject unsupported content.
- Chrome/Edge desktop and browser-emulated responsive profiles were reviewed. Firefox, physical-device and comprehensive assistive-technology compliance are not claimed.
- Installed Pillow 13.0.0 has a Low ImageMath division/modulo advisory; no triggering call is present in reviewed application paths. Updates require reviewed compatibility checks.

## Author and licensing

Author: **Tushar Khare** | [portfolio](https://tushar-khare-portfolio.netlify.app).

See [third-party notices](THIRD-PARTY-NOTICES.md). No project license is provided, as chosen by the author. Dependencies retain their own licenses; public availability alone is not a license grant.
