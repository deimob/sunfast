---
name: sheets-upload
description: Build the spreadsheet upload and ingestion pipeline (CSV, XLS, XLSX) for dashboards and analytics - asynchronous upload jobs, large and resumable uploads, streaming and multi-process parsing into pandas/pyarrow/Parquet, progress reporting, messy-workbook handling (headers, merged cells, formulas, dates, ids), schema fingerprints and re-uploads, security limits, and tests. Use when the user asks to upload sheets, import Excel or CSV files, handle big files, parse spreadsheets in the background, profile uploaded data, or feed uploaded data to the dashboard harness.
---

# Sheets upload (CSV / XLS / XLSX ingestion)

Implements the **ingest** stage that `harness-builder` assumes (`harness-builder/references/profile-dashboards.md` §2) and the rules of
`AGENTS.md` (directives 11-13, 16-18). It stops where the harness starts: the output is a **stored, profiled dataset**;
the dashboard, the model and the renderer are not part of this skill. Auth, sessions and roles come from the
`login-systems` skill. Access is by **owner user**: every dataset and upload belongs to the user who created it.

Tags: **[sibling]** done in recruitment-agent / internal-comm-studio. **[measured]** I ran it on this machine (Python
3.14, pandas 2.3.3, openpyxl 3.1.5, pyarrow 23; one run, synthetic files, so read the numbers as relative, never
absolute). **[unmeasured]** recommended from the libraries' documented behaviour; not installed or run here, so measure
before relying on it. **[proposal]** mine.

## 0. Before writing code

### 0.1 Read the repo, then ask only what it cannot answer

1. Read `AGENTS.md` first; its directives beat this file. Check what exists: queue and workers, storage, `fetchJson`,
   settings tables, the dashboards profile decisions. Do not ask what the repo answers.
2. Ask in **one message, at most three questions**, each with a recommended default, only for what is still unknown:
   - **Size and shape**: typical and maximum file size, rows, columns, sheets per workbook, concurrent uploads, and
     whether the files come from Excel, exports of other systems, or hand-made. This picks the ladder level (§0.2).
   - **Stack**: queue (default Celery + Redis, as the siblings), storage (default local disk behind a safe-path helper;
     S3-compatible later), analytics engine (default pandas + pyarrow, Parquet on disk; DuckDB/Polars if files exceed RAM).
     User-facing language: reuse the project's decision; ask only if unknown.
   - **Data sensitivity and retention**: do files contain personal data, and how long are originals and parsed data kept?
     (No default for retention: ask.)
3. Formats are fixed by the user: **CSV, XLS, XLSX**. Do not add `.xlsm`, `.xlsb`, `.ods` or `.tsv` without being asked
   (macro-enabled files are rejected, see `security-and-limits.md`).

### 0.2 Scope ladder: build only the levels requested

| Level | Builds | Read |
|---|---|---|
| **U1 Small and simple** | One file, one table, CSV or XLSX or XLS, size cap enforced while streaming, content validation, stored original, a worker job that parses it into a typed Parquet table + profile, status polling. Never parsed in the API process | `upload-api.md` §1-3, `parsing-engines.md` §1-3, `security-and-limits.md` §1-3, `testing.md` §1-2 |
| **U2 Asynchronous with progress** | Persisted state machine, stage and percentage, live progress (polling first, SSE if the project has it), cancel, retry, human error messages, abandoned-upload cleanup, frontend uploader with toasts | `upload-api.md` §4-6, `frontend-uploader.md` §1, §3 |
| **U3 Large files** | Chunked and resumable upload, streamed CSV → Parquet with bounded memory, dedicated worker queue and pool, proxy and timeout settings, hash dedupe | `upload-api.md` §7-8, `parsing-engines.md` §4-5, `frontend-uploader.md` §2 |
| **U4 Messy workbooks** | Multiple sheets, hidden sheets, header detection, merged cells, formulas without cached values, dates and epochs, ids with leading zeros, several tables per sheet, a confirmation step where the user maps what the parser guessed | `messy-workbooks.md`, `parsing-engines.md` §6 |
| **U5 Lifecycle and scale** | Schema fingerprints, re-upload and refresh, drift diff, append, dataset versions, retention and deletion, process-pool parsing across sheets and files, partitioned Parquet, quotas, observability, benchmarks | `upload-api.md` §9, `parsing-engines.md` §7-8, `testing.md` §4 |

How to choose and proceed:
- **The user named the scope** ("just CSV and small xlsx", "with chunked uploads"): build exactly that, without re-asking.
- **The prompt is vague** ("add sheet uploads"): ask §0.1, then build **U1 and U2**, and stop.
- **Never build beyond the requested level**, and never open the references of a level that is out of scope.
- **After each level**: run that level's tests, then report in a few lines what exists, what was verified and what was
  deliberately not built. When the scope was inferred, ask before starting the next level.
- Later requests are the next level. Do not rebuild earlier ones; read the existing code before extending it.

## 1. Non-negotiable behaviours

1. **Never parse in the API process.** The upload route streams bytes to disk, checks the size, records the upload and
   enqueues a job. Parsing runs in a worker with its own memory limit. **[sibling pattern]** (the CV route streams to disk
   with a cap; parsing happens elsewhere)
2. **The size cap is enforced while streaming**, never after reading the file into memory, and a partial file is removed
   on any failure. **[sibling]** (`_stream_upload_to_disk`, 1 MiB chunks)
3. **Limits are data, not constants.** Maximum bytes, rows, columns, sheets, cells, uncompressed size, compression ratio,
   chunk size and TTLs live in a typed settings table; a missing setting is an explicit error naming it. The error text
   shows the **real** configured limit. Do not copy the sibling's `DEFAULT_MAX_CV_UPLOAD_BYTES` fallback or its hard-coded
   "15 MB" message. (`AGENTS.md` 16)
4. **Validate by content, not by name or `Content-Type`**: magic bytes, zip structure, entry counts, declared
   uncompressed size, macros, encryption, external links. See `security-and-limits.md`. (`AGENTS.md` 13)
5. **The original is immutable and content-addressed**: stored under a random name outside any web root, with its
   `sha256`; the user's filename is display metadata only and is never used in a path.
6. **A persisted state machine drives everything**: `uploading → uploaded → queued → validating → parsing → profiling →
   ready`, plus `failed`, `rejected`, `canceled`, `expired`. Each worker step is idempotent; a crash leaves a state the
   user can see and retry. Every terminal state has a message a person can act on.
7. **CSV is read as text first, then cast with counted failures.** Streaming type inference fails mid-file on a late bad
   value, and inference strips leading zeros. Read lossless, then cast per column and report how many values failed.
   **[measured]**
8. **Ids, codes, postal codes and phone numbers are text.** A column is numeric only when every non-empty value is a
   clean number *and* none has a leading zero. **[measured]**
9. **Never evaluate formulas.** Use cached values; if a file was never calculated by Excel the value is empty: detect it,
   warn, and say so to the user. **[measured]**
10. **Memory is bounded.** Stream or chunk; never `read()` a whole file; never hold more than a few batches; cap rows,
    columns and cells; the worker has a container memory limit and recycles processes.
11. **Parallelism is chosen by what the reader is.** Threads do not speed up pure-Python parsers (**measured**: 4 threads
    were *slower* than serial on a multi-sheet xlsx; 4 processes were about 2x faster). Use native multithreaded readers
    (pyarrow, Polars, DuckDB) for CSV, a native Excel reader for xlsx **[unmeasured]**, and processes across sheets/files.
12. **Output is columnar**: typed Parquet per table, plus a profile and warnings in the database. The model, if any, sees
    the profile and aggregates, never raw rows of personal-data columns (`harness-builder`).
13. **Cell and header text are untrusted data.** Never `eval`/`exec`/`DataFrame.query` on them, wrap them as quoted data
    when they reach a model, strip control characters, and neutralise formula injection on any export.
14. **One boundary translates errors** into `{code, message}`; never raw exceptions or stack traces in responses or in the
    UI. Logs carry file ids and counts, never cell contents. (`AGENTS.md` 18)
15. **Time is UTC from the project clock.** (`AGENTS.md` 17)
16. **Generated fixtures only.** Tests build their files in code; no customer file is committed. (`AGENTS.md` 6)

## 2. Workflow (per level; skip steps a level does not need)

1. **Settings and models**: ingest settings table, `uploads`, `datasets` (+ `ingest_jobs` if separate), migration with a
   single head.
2. **Validation core** (pure functions): sniff format, zip checks, limits. Unit-test before wiring routes.
3. **Parsers** (pure functions over a path): `read_csv_to_parquet`, `read_xlsx`, `read_xls`, normalisation, casting,
   profile, fingerprint. No web, no queue.
4. **Storage helpers**: safe paths, sha256 while writing, atomic rename, cleanup.
5. **API**: init, upload (or chunk endpoints), complete, status, cancel, retry, delete. Thin routes.
6. **Worker task**: the state machine; progress writes; failure translation; idempotent.
7. **Frontend uploader**: validation for UX only, progress, cancel, status polling or SSE, toasts.
8. **Tests**: `testing.md`; targeted first; the security suite when routes, uploads or file parsing changed.
9. **Docs**: user-facing guide (accepted formats, limits, what happens with messy files) and the ops notes (queue,
   memory, proxy limits).

## 3. Library choice at a glance

Details, code and numbers in `references/parsing-engines.md`.

| Case | Use | Why |
|---|---|---|
| CSV, any size | **pyarrow `open_csv`** streaming → Parquet (all columns as text first) | multithreaded, bounded memory, lossless **[measured]** |
| CSV, small, in-memory analysis | `pd.read_csv(..., engine="pyarrow", dtype_backend="pyarrow")` | 4.5x faster than the default C engine and 4x less memory here **[measured]**; does **not** preserve leading zeros even with `dtype=str` **[measured]** |
| XLSX | a native reader: **python-calamine** (via `pd.read_excel(engine="calamine")`, pandas ≥ 2.2) **[unmeasured]**; fallback `openpyxl` `read_only=True, data_only=True` | openpyxl is pure Python: about 3k rows/s here for 40k × 4 **[measured]** |
| XLS | calamine, else `xlrd` (2.x reads `.xls` only) **[unmeasured]** | 65,536-row format limit |
| Many sheets or files | `ProcessPoolExecutor` across sheets/files | **[measured]** ~2x with 4 processes; threads slower |
| Larger than RAM / SQL-style profiling | DuckDB over Parquet **[unmeasured]** | no full load |
| Quick profile on the typed table | pandas on selected columns (`pq.read_table(columns=[...])`) | **[measured]** 0.9 s for 2 of 4 columns of 1.5M rows |

## 4. Known gaps in the sibling (do not copy blindly)

| Gap | Where | What this skill does |
|---|---|---|
| Hard-coded default size and a "15 MB" message independent of the configured limit | `admin_candidates.py` | Limits are data; messages quote them |
| Global `client_max_body_size 20m` fits CV uploads, not spreadsheets | `admin-frontend/nginx.conf` | Chunk size below the proxy limit, or a dedicated location |
| Workers use the threads pool or `solo`, which suit I/O work | `docker-compose.yml` | A separate ingest queue with a prefork pool for CPU-bound parsing |
| No pandas/openpyxl/pyarrow dependency in either backend | `requirements.txt` | Add pinned upper bounds and test them (`security_config` pattern) |
| Upload content type guessed from `content_type` then extension | `_save_and_normalize_cv` | Content sniffing, never the header |

## 5. References

- `references/upload-api.md`: endpoints, state machine, tables, chunked and resumable protocol, queue and proxy settings.
- `references/parsing-engines.md`: format detection, engine matrix, measured numbers, CSV and Excel pipelines, memory, benchmarks.
- `references/messy-workbooks.md`: the catalogue of real-world spreadsheet problems and how to handle each.
- `references/security-and-limits.md`: content validation, zip bombs, macros, XXE, limits table, export safety, retention.
- `references/frontend-uploader.md`: React uploader, chunk loop, progress, cancel, status.
- `references/testing.md`: generated fixtures, trap files, unit/integration/performance tests.
- `references/checklist.md`: pre-merge checklist.
