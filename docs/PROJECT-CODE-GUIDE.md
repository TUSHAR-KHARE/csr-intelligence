# CSR Intelligence - code guide

This guide describes the existing local portfolio application, with no new architecture or feature proposal.

```mermaid
flowchart LR
    A[CSV or XLSX] --> B[Flask guards and bounded private intake]
    B --> C[Short-lived parser subprocess]
    C --> D[Source records and provenance]
    D --> E[Cleaning and row validation]
    E --> F[Authoritative analytics engine]
    F --> G[Owner-scoped disposable cache]
    G --> H[Dashboard with applied filters]
    G --> I[Accepted export snapshot]
    I --> J[PDF, Excel and PNG]
```

| Directory/module | Responsibility |
|---|---|
| `src/ingestion` | Read CSV/XLSX without saving the source or executing formulas; retain original values, formula/cache metadata and row identity. |
| `src/cleaning` | Deterministic parsing/normalization; distinguish missing, invalid and valid values. |
| `src/validation` | Operational status, delivery/timeliness derivations, corrections and diagnostics under the approved rules. |
| `src/analytics` | Twelve KPIs, filter cohorts and seven chart datasets; exact decimal strings and coverage metadata. |
| `src/web/__init__.py` | Local Flask factory, guards, request/response bounds, owner-scoped routes and trusted view assembly. |
| `src/web/processing.py`, `streams.py` | Spawned parser, bounded intake/result transport, temporary cleanup and failure isolation. |
| `src/web/store.py` | Disposable owner-bound engine cache; eviction is not an inactivity timeout for a live dashboard. |
| `src/web/static/session.mjs`, `export_request.mjs` | Document-memory report state, transactional replacements, bounded recovery and stale-response protection. |
| `src/web/static/dashboard.mjs`, `charts.mjs` | Presentation of server values; pending filter controls are separate from applied analysis. Labels use text nodes. |
| `src/exports` | Immutable accepted-selection context and sample/PDF/native-chart Excel/full-resolution PNG output. |
| `tests` | Synthetic unit/integration, lifecycle, privacy, analytical and rendering regressions. |

Start reading at `src/web/__main__.py`, then the factory upload route, `Processor.run`, `load_engine` and `AnalyticsEngine.analyze`. Follow `/api/analyze` for filtering and `resolve_export_context` for exports. Read the methodology and KPI definitions in README.md before changing a business rule.

A report's bytes/hash, original validation cutoff and accepted filter/chart selection are kept together. Replacement succeeds before changing the active dataset. Tab ownership is checked before retrieving a cached engine; submitted KPI values never become authoritative. Fresh visits do not restore a previous upload. Theme preference is the only intentional persistent browser preference. The backend cache can reclaim an entry while a live tab retains its source for authorized rebuilding.

The upload parser uses a trusted private result file, never an uploaded pickle. A single active parser and bounded request/cache limits remain; no five-job background admission queue is implemented. Multiple files are not merged. Existing independent-tab and repeated/replacement report workflows are preserved.

Keep actual CSR records and generated private reports outside Git. For a portfolio walkthrough, use Explore demo, the CSV/XLSX sample controls, filters, records and the three analytical downloads. Explain invalid/excluded rows, name normalization, source traceability and the difference between pending and applied filters. State known limitations honestly. Do not present Linux/cloud/deployment or comprehensive accessibility qualification as complete.
