# Testing the upload pipeline

Principles from `AGENTS.md` 1, 6, 12 and the siblings' test layout: targeted tests while working, the security suite when
routes, uploads or file parsing change, **fixtures generated in code**, and never a customer file in the repository.
Parsers are pure functions over a path, so almost everything is testable without a queue, a web server or a model.

Section map: §1-2 U1, §3 U2/U3, §4 U5.

## 1. Fixtures (generated, tiny, deterministic)

```python
import datetime as dt
import io
import zipfile

from openpyxl import Workbook


def make_csv(path, rows=100, *, encoding="utf-8", delimiter=",", ragged_at=None, bad_number_at=None):
    lines = [delimiter.join(["Sucursal", "Código postal", "Importe", "Fecha"])]
    for i in range(rows):
        amount = "n/a" if i == bad_number_at else f"{i}.5"
        lines.append(delimiter.join(["San Nicolás", f"0{1000 + i % 900:04d}", amount, f"2026-01-{1 + i % 9:02d}"]))
    if ragged_at is not None:
        lines.insert(ragged_at, "fila" + delimiter + "rota")
    with open(path, "wb") as f:
        f.write("\r\n".join(lines).encode(encoding))


def make_messy_xlsx(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Datos"
    ws["A1"] = "Reporte mensual"                      # title above the table
    ws.merge_cells("A1:D1")
    ws.append([])
    ws.append(["id", "cp", "importe", "fecha"])
    for i in range(1, 6):
        ws.append([i, f"0{1000 + i}", i * 10.5, dt.datetime(2026, 1, i)])
    ws.append(["x", "01010", "#N/A", None])           # mixed type, error cell
    ws.append(["Total", None, 99.9, None])             # totals row
    ws["A9"] = "=SUM(C4:C8)"                           # formula with no cached value (never opened in Excel)
    ws.cell(row=300000, column=1).value = None         # inflates the used range
    hidden = wb.create_sheet("Oculta")
    hidden.sheet_state = "hidden"
    hidden.append(["a"])
    wb.save(path)


def make_zip_bomb(path, declared_mb=50):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "x")
        z.writestr("xl/workbook.xml", "x")
        z.writestr("xl/worksheets/sheet1.xml", b"0" * declared_mb * 1_000_000)
    open(path, "wb").write(buf.getvalue())


def make_macro_xlsx(path):
    with zipfile.ZipFile(path, "w") as z:
        for name in ("[Content_Types].xml", "xl/workbook.xml", "xl/vbaProject.bin"):
            z.writestr(name, "x")
```

Large files for performance tests are generated at test time (`numpy` + `DataFrame.to_csv`) into `tmp_path` and marked slow.

## 2. Unit tests (U1): pure functions

| Area | Tests |
|---|---|
| Detection | xlsx, xls (OLE header), csv; an `.xlsx` renamed `.csv` and the reverse; docx-like zip → `unsupported_format`; corrupt zip → `corrupt_file`; empty file; binary garbage with a NUL byte → `not_text` |
| Zip safety | bomb rejected by ratio; entry-count cap; `vbaProject.bin` → `macros_not_allowed`; path traversal names rejected; limits come from settings (a missing one raises `IngestSettingsMissing` naming the field) |
| Encoding and delimiter | utf-8, utf-8 with BOM, utf-16 with BOM, cp1252 with accents (`San Nicolás`), `;` and tab delimiters, `sep=;` first line, trailing delimiter |
| CSV text pass | ragged rows skipped and counted, header dedupe (`Total`, `Total_2`), empty header → `column_N`, `max_rows` aborts and removes the partial output, quoted newlines |
| Plan and cast | leading zeros stay text; accounting negatives `(1,234.50)` → -1234.5; `15%`, `$2,000`; a late bad value is counted not dropped; blanks are null not failures; integer column with `1.5` in it becomes decimal; ISO dates; `min_ratio` boundary |
| Excel reader | hidden sheet listed; inflated range stops early; `max_rows`/`max_cells` rejections; formula without cached value warned; error cell counted; mixed column → text with minority count; epoch reported |
| Header detection | title rows above, no title, ambiguous all-text grid has margin 0 (asks) |
| Profile and fingerprint | null shares, distinct counts, ranges; **same columns in a different order → same fingerprint**; a renamed column → different fingerprint |
| Export safety | `safe_cell` neutralises `=`, `+`, `-`, `@`, tab; numbers untouched |
| Personal data | `classify_column` for emails, phones, CURP/RFC samples and name hints |
| No dynamic evaluation | tree-scan test: no `eval(`, `exec(`, `pd.eval`, `.query(` on user-derived text under `src/` |

Rules: assert on **values and counts**, not just "no exception"; keep each fixture a few KB; one behaviour per test.

## 3. API, worker and state-machine tests (U2/U3)

Use the project's `TestClient` and database fixtures (role guard rules apply: application code runs with its production
role). Call the task function **directly** (`run_dataset(dataset_id)`); do not depend on a broker.

| Test | Asserts |
|---|---|
| Upload happy path | `202`, a `queued` dataset, original stored under a random name, `sha256` recorded, **no parsing in the request** (patch the parser to fail: the request still succeeds) |
| Size cap | a body over the limit → `413` with the configured limit in the message, the partial file is removed, no row created |
| Content type lies | `Content-Type: text/csv` on an xlsx body is accepted as xlsx; a `.xlsx` name on text is csv |
| Ownership | user B gets `404` for user A's dataset, upload, chunk, retry, delete, events; the route inventory lists the new routes |
| Concurrency limit | the N+1th concurrent ingest → `429` |
| State machine | `queued → validating → parsing → profiling → ready`; `rejected` for macros; `failed` when the parser raises; a second `run_dataset` for the same id is a no-op (atomic claim); cancel mid-parse ends `canceled` and removes partial output |
| Crash recovery | a dataset stuck in `parsing` with an expired lease is re-queued once, then `failed` after `max_attempts`; the re-run starts from clean output |
| Progress | stage and percentage only increase; writes are throttled |
| Warnings | `leading_zeros_lost`, `cast_failures`, `rows_skipped`, `formulas_without_values` appear with counts |
| Logs | `caplog` shows ids and counts and **never** a cell value from the fixture |
| Chunks (U3) | out-of-order chunks; a duplicated chunk is idempotent; a wrong `X-Chunk-Sha256` → `422 chunk_corrupt`; a chunk over the expected size → `413`; `complete` with a missing chunk → `409`; resume lists the received indexes; expired uploads are cleaned; a client cannot choose the chunk size; declared size over the cap fails at init |
| Review (U4) | ambiguous dates → `needs_review` with the question; `mapping` resumes and finishes; the confirmed mapping is reused on a same-fingerprint refresh |
| Frontend (Vitest) | `uploadInChunks` with a fake `fetchJson`: resumes from the received set, retries a 500, does not retry a 422, aborts on cancel; `useDatasetStatus` stops at a terminal state and clears its timer; the uploader reads limits from the server and renders warnings and a `StatusPill` per state |

Run the project's security suites as well (`AGENTS.md` 12) when routes, uploads or parsing change.

## 4. Performance and scale (U5)

Marked `@pytest.mark.slow`, excluded from the default run, run before merging a parser or dependency change and in a
nightly job if one exists. Budgets are **settings of the test**, set from a benchmark on the user's hardware, never copied
from this skill's numbers.

- **Throughput and memory**: generate 1M and 5M row CSVs and a multi-sheet xlsx; assert wall time under the budget and peak
  memory under the limit (measure RSS from a subprocess, for example with `psutil`; `tracemalloc` does not see Arrow
  allocations).
- **Bounded memory proof**: parse a CSV 10x bigger than the memory budget and assert it completes (streaming, not loading).
- **Determinism**: parsing the same file twice yields byte-identical typed Parquet schema and the same fingerprint.
- **Equivalence**: the typed output equals a pandas reference computed on the generated data (sums per category, row counts,
  min/max), so an optimisation cannot change results. Reuse the "known answers" workbooks of the dashboard evals
  (`harness-builder` dashboards profile §9).
- **Concurrency**: two parses of the largest file in parallel stay under the worker's memory limit.
- **Regression log**: record timings per library version in the PR description when dependencies change.
