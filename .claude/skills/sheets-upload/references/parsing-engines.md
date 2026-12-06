# Parsing engines and pipelines

Everything marked **[measured]** was run on one machine (Windows 11, 12 logical CPUs, Python 3.14, pandas 2.3.3,
openpyxl 3.1.5, pyarrow 23, one run, synthetic files). Use the numbers to compare options with each other, never as
promises. Everything marked **[unmeasured]** (python-calamine, xlrd, Polars, DuckDB, olefile) was not installed here:
benchmark it on the user's real files before committing (§8). The two pipelines below are the code that was run.

Section map: §1-3 U1, §4-5 U3, §6 U4, §7-8 U5.

## 1. Format detection (content, not names)

`detect_kind(path) -> "xlsx" | "xls" | "csv"` in `security-and-limits.md` §1 decides from bytes:
- `PK\x03\x04` and a zip with `xl/workbook.xml` → **xlsx** (after the zip checks); `xl/vbaProject.bin` → rejected (macros).
- OLE magic `D0 CF 11 E0 A1 B1 1A E1` → **xls**. An *encrypted* xlsx is also an OLE file, so a failure to read an "xls"
  must say "unreadable or password-protected" instead of "corrupt". **[unmeasured]** (olefile can list the
  `EncryptedPackage` stream to tell them apart.)
- Anything else must be text: no NUL bytes in the first 64 KiB (UTF-16 only with a BOM), decodable, with a plausible
  delimiter. Otherwise `unsupported_format`.
- The user's extension and `Content-Type` are hints for the UI only.

## 2. Engine matrix

| Task | Choice | Evidence |
|---|---|---|
| CSV → Parquet, any size | `pyarrow.csv.open_csv` (streaming, multithreaded, bounded memory) | 1.5M rows × 4 cols (69 MB): **1.5 s** raw text pass **[measured]** |
| CSV → DataFrame, in memory | `pd.read_csv(engine="pyarrow", dtype_backend="pyarrow")` | **0.11 s** and **47 MB** versus **2.15 s** and **204 MB** with the default C engine **[measured]**. Types are inferred: leading zeros are lost even with `dtype=str` (`'01010'` → `'1010'`) **[measured]** |
| CSV chunked with pandas | `pd.read_csv(chunksize=250_000, usecols=[...])` | 1.0 s for one numeric column of 1.5M rows **[measured]** |
| XLSX | `pd.read_excel(engine="calamine")` / `python-calamine` (Rust) | **[unmeasured]** |
| XLSX fallback | `openpyxl.load_workbook(read_only=True, data_only=True)` | one 40k × 4 sheet: **12.7 s** (~3k rows/s) **[measured]**; pure Python |
| XLS | calamine, or `xlrd` 2.x (reads `.xls` only) | **[unmeasured]**; 65,536-row limit of the format |
| Several sheets/files | processes | 4 sheets × 40k rows via openpyxl: serial 48.7 s, **4 threads 55.8 s**, **4 processes 24.8 s** **[measured]** |
| One call for all sheets | `pd.read_excel(sheet_name=None)` | 27.2 s versus 48.7 s for four separate `read_excel` calls on the same file **[measured]**: never loop `read_excel` per sheet |
| Typed storage | Parquet + zstd | 1.5M rows: 69 MB CSV → **16.6 MB** streamed, **23.5 MB** from pandas **[measured]** |
| Column subset from Parquet | `pq.read_table(path, columns=[...])` | **0.9 s** for 2 of 4 columns **[measured]** |

Why not threads for Excel: openpyxl, xlrd and the pandas C CSV parser run Python bytecode or hold the GIL; threads add
overhead (measured: slower). Native readers (pyarrow, calamine, Polars, DuckDB) do the heavy work outside the GIL, so
they are fast on their own and CSV readers use several cores internally. Python 3.14 still has the GIL unless you run the
optional free-threaded build; do not assume it.

Polars (`scan_csv`, lazy, multithreaded) and DuckDB (`read_csv`, SQL over Parquet) are good fits for files larger than
RAM or SQL-style profiling **[unmeasured]**. Adopt one only after a benchmark shows pyarrow + pandas is not enough, and pin
it with an upper bound.

## 3. The pipeline (U1)

Flow: **sniff → raw text Parquet → infer a plan from a sample → typed Parquet with counted failures → profile**.

1. `sniff_text` picks encoding and delimiter. UTF-8 (BOM aware) first, UTF-16 by BOM, otherwise **cp1252** (what Excel
   writes on Windows). Autodetection libraries guess between 8-bit code pages: `charset_normalizer` called cp1252 bytes
   **cp1250** here **[measured]**, so do not use it to decide; show the user a decoded sample in U4 when the file had
   non-ASCII bytes.
2. `raw_csv_to_parquet` reads **every column as text**, so nothing is inferred, truncated or reformatted. It normalises
   headers (`unique_headers`), enforces `max_rows` while streaming, skips ragged rows and **counts** them (report them as a
   warning), and writes `*.tmp` renamed at the end. Quoted newlines are enabled (`newlines_in_values=True`); the
   documentation says this reduces multi-threaded speed, so benchmark if it matters.
3. `infer_plan` looks at a sample (the first 50,000 rows) and picks `integer | decimal | date | text` per column with a
   threshold `min_ratio` (from settings; for example 0.95 means 95% of non-empty values must parse). A column where **any**
   value has a leading zero stays text (ids, postal codes, phone numbers).
4. `cast_to_parquet` casts batch by batch with a **vectorised strict path** and a **tolerant fallback** (currency symbols,
   thousands separators, percent signs, accounting negatives). A value that does not fit becomes null and is **counted**
   per column (`fails`), never dropped silently: the count goes to `warnings` and the profile. **[measured]** the fast path
   cut the cast pass from 9.8 s to 1.7 s on 1.5M rows.
5. Profile the typed Parquet (§5) and compute the schema fingerprint.

Known limits of this code (say so in the profile warnings or U4 review): decimal separator is `.` and thousands `,`
(a locale decision: take it from the brand record or ask), dates are ISO `YYYY-MM-DD` only (ambiguous `dd/mm` vs
`mm/dd` and datetimes are a U4 decision), and a sample of 50,000 rows can miss a late bad value, which the cast pass then
counts.

```python
# ingest_csv.py
import codecs, csv, os, re
from collections import Counter
import pandas as pd, pyarrow as pa, pyarrow.csv as pacsv, pyarrow.parquet as pq, pyarrow.compute as pc

SNIFF_BYTES = 64 * 1024
DELIMS = (",", ";", "\t", "|")


class Rejected(Exception):
    def __init__(self, code, message): super().__init__(code); self.code, self.message = code, message


def sniff_text(path):
    """-> (encoding, delimiter). utf-8 first (BOM aware), then utf-16 by BOM, else cp1252 (Excel on Windows)."""
    with open(path, "rb") as f:
        head = f.read(SNIFF_BYTES)
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc = "utf-16"
    else:
        if b"\x00" in head:
            raise Rejected("not_text", "The file does not look like a CSV text file.")
        enc = "utf-8-sig" if head.startswith(b"\xef\xbb\xbf") else "utf-8"
        try:
            codecs.getincrementaldecoder(enc)().decode(head, final=False)   # tolerates a cut at the end of the sample
        except UnicodeDecodeError:
            enc = "cp1252"                                                  # never trust autodetect between 8-bit codepages
    text = codecs.getincrementaldecoder(enc)(errors="replace").decode(head, final=False)
    lines = [ln for ln in text.splitlines()[:50] if ln.strip()]
    best, best_score = ",", (0, 0)
    for d in DELIMS:
        counts = [len(r) for r in csv.reader(lines, delimiter=d)]
        if not counts: continue
        n, freq = Counter(counts).most_common(1)[0]
        if n > 1 and (freq, n) > best_score:
            best, best_score = d, (freq, n)
    return enc, best


def unique_headers(raw):
    seen, out = Counter(), []
    for i, h in enumerate(raw, 1):
        name = re.sub(r"\s+", " ", (h or "").replace("\ufeff", "")).strip() or f"column_{i}"
        seen[name] += 1
        out.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return out


def raw_csv_to_parquet(path, out_path, *, enc, delim, max_rows, progress=None, block_size=8 << 20):
    """Lossless pass: every column as text. Returns (columns, rows, skipped_rows)."""
    with open(path, "r", encoding=enc, newline="") as f:
        header = next(csv.reader(f, delimiter=delim), None)
    if not header:
        raise Rejected("empty_file", "The file is empty.")
    names = unique_headers(header)
    skipped = []
    def on_bad(row): skipped.append(row.actual_columns); return "skip"
    size = os.path.getsize(path)
    with pa.OSFile(path, "rb") as src:
        reader = pacsv.open_csv(
            src,
            read_options=pacsv.ReadOptions(encoding=enc, column_names=names, skip_rows=1, block_size=block_size),
            parse_options=pacsv.ParseOptions(delimiter=delim, invalid_row_handler=on_bad, newlines_in_values=True),
            convert_options=pacsv.ConvertOptions(column_types={n: pa.string() for n in names}, strings_can_be_null=False),
        )
        writer, rows = None, 0
        for batch in reader:
            table = pa.Table.from_batches([batch])
            rows += table.num_rows
            if rows > max_rows:
                raise Rejected("too_many_rows", f"The file has more than {max_rows:,} rows.")
            writer = writer or pq.ParquetWriter(out_path + ".tmp", table.schema, compression="zstd")
            writer.write_table(table)
            if progress: progress(min(src.tell() / size, 1.0))
        if writer is None:
            raise Rejected("empty_file", "The file has a header but no data rows.")
        writer.close()
    os.replace(out_path + ".tmp", out_path)
    return names, rows, len(skipped)

_NUM = re.compile(r"^\(?-?[$€£]?\s*\d{1,3}(,\d{3})*(\.\d+)?\)?%?$|^-?[$€£]?\s*\d+(\.\d+)?%?$")

def clean_number(s):
    """Text -> numeric-ready text: accounting negatives '(1,234.00)' become '-1234.00'; symbols and separators are removed.
    The thousands separator is ',' and the decimal point '.': a locale decision, take it from the brand record."""
    s = s.str.replace(r"^\((.*)\)$", lambda m: "-" + m.group(1), regex=True)
    return s.str.replace(r"[,$€£\s%]", "", regex=True)


def infer_plan(sample: pd.DataFrame, min_ratio: float):
    """Per column: (kind, failures_in_sample). A leading zero keeps the column as text."""
    plan = {}
    for name in sample.columns:
        s = sample[name].astype("string").str.strip()
        s = s[s.notna() & (s != "")]
        if s.empty: plan[name] = ("text", 0); continue
        if s.str.match(r"^0\d+$").any(): plan[name] = ("text", 0); continue          # codes: keep as typed
        numeric = pd.to_numeric(clean_number(s), errors="coerce")
        ok = numeric.notna().mean()
        if ok >= min_ratio and s.str.match(_NUM).mean() >= min_ratio:
            integral = bool((numeric.dropna() == numeric.dropna().round()).all()) and not s.str.contains(r"\.").any()
            plan[name] = ("integer" if integral else "decimal", int((~numeric.notna()).sum())); continue
        dt = pd.to_datetime(s, errors="coerce", format="%Y-%m-%d")
        if dt.notna().mean() >= min_ratio: plan[name] = ("date", int(dt.isna().sum())); continue
        plan[name] = ("text", 0)
    return plan

ARROW = {"integer": pa.int64(), "decimal": pa.float64(), "date": pa.date32(), "text": pa.string()}

def _blank_to_null(arr):
    trimmed = pc.utf8_trim_whitespace(arr)
    return pc.if_else(pc.equal(trimmed, ""), pa.scalar(None, pa.string()), trimmed)


def _fast_cast(arr, kind):
    """Vectorised and strict: raises ArrowInvalid on any value it cannot read, so the caller can fall back."""
    s = _blank_to_null(arr)
    if kind == "integer": return pc.cast(s, pa.int64())
    if kind == "decimal": return pc.cast(s, pa.float64())
    if kind == "date":
        out = pc.strptime(s, "%Y-%m-%d", unit="s", error_is_null=True).cast(pa.date32())
        return out
    return s


def _slow_cast(arr, kind):
    """Tolerant: currency symbols, thousands separators, percent signs. Values that still fail become null."""
    s = arr.to_pandas()
    if kind in ("integer", "decimal"):
        num = pd.to_numeric(clean_number(s), errors="coerce")
        if kind == "integer": num = num.where(num == num.round())
        return pa.array(num, type=ARROW[kind], from_pandas=True)
    dt = pd.to_datetime(s, errors="coerce", format="%Y-%m-%d")
    return pa.array(dt.dt.date, type=pa.date32())


def cast_to_parquet(raw_path, out_path, plan, progress=None):
    """Typed pass. Values that do not fit become null and are COUNTED, never dropped silently."""
    pf = pq.ParquetFile(raw_path)
    schema = pa.schema([(n, ARROW[k]) for n, (k, _) in plan.items()])
    fails = Counter(); writer = pq.ParquetWriter(out_path + ".tmp", schema, compression="zstd"); done = 0
    for batch in pf.iter_batches(batch_size=250_000):
        cols = []
        for name, (kind, _) in plan.items():
            arr = batch.column(name)
            blanks = _blank_to_null(arr).null_count
            if kind == "text":
                out = _blank_to_null(arr)
            else:
                try:
                    out = _fast_cast(arr, kind)
                except pa.ArrowInvalid:
                    out = _slow_cast(arr, kind)
                if isinstance(out, pa.ChunkedArray): out = out.combine_chunks()
                fails[name] += max(out.null_count - blanks, 0)
            cols.append(out)
        writer.write_table(pa.Table.from_arrays(cols, schema=schema))
        done += batch.num_rows
        if progress: progress(done / pf.metadata.num_rows)
    writer.close(); os.replace(out_path + ".tmp", out_path)
    return dict(fails)
```

### Excel (U1, bounded sheets)

`pd.read_excel` hides three problems that matter here: it re-opens the workbook per call, it silently drops trailing
all-empty rows (a formula with no cached value vanished from the output **[measured]**), and it converts Python objects
(`None` → `NaN`/`NaT`) before you can count them. For a controlled pipeline read cells directly and keep native types:

- `data_only=True` returns the **cached** result of a formula. A file never calculated by Excel (generated by a library)
  has no cached values and reads as `None` **[measured]**: warn "the formulas in sheet X have no stored result".
- A cell touched far below the data inflates the used range: `calculate_dimension()` said `A1:B200000` for a sheet with
  two rows of data **[measured]**. Stop after a run of empty rows (`max_empty_run`) and enforce `max_rows` and `max_cells`.
- Read-only worksheets do not expose `merged_cells` **[measured]**; U4 opens the sheet in normal mode when it needs merges
  (bounded by the cell cap), or infers merged headers from `NaN` runs.
- `wb.epoch` tells the date system (1900 vs 1904). Error cells arrive as strings like `#N/A`.
- Hidden sheets are listed with `sheet_state`; skip them unless the user asks.
- Build the DataFrame with `dtype=object` so `None` and native types survive until `resolve_column` counts them.

```python
# ingest_xlsx.py (Rejected comes from the CSV module)
import datetime as dt
from collections import Counter
import pandas as pd, pyarrow as pa
from openpyxl import load_workbook

def visible_sheets(path):
    wb = load_workbook(path, read_only=True, data_only=True)      # data_only: cached values, formulas are never evaluated
    try:
        return [(ws.title, ws.sheet_state) for ws in wb.worksheets], wb.epoch
    finally:
        wb.close()

def read_sheet_rows(path, sheet, *, max_rows, max_cells, max_empty_run=200):
    """Rows as lists, stopping after a long run of empty rows (a touched cell far below inflates the used range)."""
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows, empty_run, width, cells = [], 0, 0, 0
        for row in wb[sheet].iter_rows(values_only=True):
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in row):
                empty_run += 1
                if empty_run >= max_empty_run: break
                rows.append(row); continue
            empty_run = 0
            rows.append(row); width = max(width, len(row)); cells += len(row)
            if len(rows) > max_rows: raise Rejected("too_many_rows", f"More than {max_rows:,} rows.")
            if cells > max_cells: raise Rejected("too_many_cells", "The sheet is too large.")
        while rows and all(v is None or (isinstance(v, str) and not v.strip()) for v in rows[-1]): rows.pop()
        return [list(r) + [None] * (width - len(r)) for r in rows]
    finally:
        wb.close()

def resolve_column(series):
    """-> (pyarrow array, kind, mixed_count). Native cell types win; a mixed column becomes text and is reported."""
    vals = series.where(series.notna(), None)
    non_null = [v for v in vals if v is not None and not (isinstance(v, str) and not v.strip())]
    if not non_null: return pa.array([None] * len(vals), pa.string()), "text", 0
    kinds = Counter("bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float))
                    else "datetime" if isinstance(v, (dt.datetime, dt.date)) else "text" for v in non_null)
    if len(kinds) == 1:
        (kind,) = kinds
        clean = [None if (isinstance(v, str) and not v.strip()) else v for v in vals]
        if kind == "bool": return pa.array(clean, pa.bool_()), "bool", 0
        if kind == "number":
            return (pa.array(clean, pa.int64()), "integer", 0) if all(isinstance(v, int) or v is None or float(v).is_integer() for v in clean) \
                   else (pa.array(clean, pa.float64()), "decimal", 0)
        if kind == "datetime": return pa.array([pd.Timestamp(v) if v is not None else None for v in clean], pa.timestamp("us")), "datetime", 0
        return pa.array([None if v is None else str(v) for v in clean], pa.string()), "text", 0
    # mixed: keep everything as text so nothing is lost, and count the minority kinds
    major = kinds.most_common(1)[0][1]
    return pa.array([None if v is None else str(v) for v in vals], pa.string()), "text", len(non_null) - major
```

An in-memory sheet is bounded by `max_cells`; above it, use calamine in chunks or reject with a message that quotes the
limit (U5).

## 4. Large CSV (U3)

- Stream with `open_csv`; never `read_csv` a large file into one DataFrame. Memory stays near `block_size` × threads, not
  the file size. `block_size` 4-16 MiB is a sane range to benchmark.
- Report progress from `src.tell() / size` (an estimate: the reader reads ahead).
- A bad value after the sample does not abort the run, because pass 1 is all text and pass 2 counts failures.
  **[measured]**: streaming inference with an `int64` column and a late `'oops'` raised `ArrowInvalid` mid-file, which is
  why inference is separate.
- `max_rows` is enforced per batch; abort early with `too_many_rows` and delete the partial output.
- Cancel between batches. Always remove `*.tmp` in a `finally`.
- If one column dominates size (free text), skip dictionary encoding for it or drop it from the typed output when no
  chart can use it; keep it in the raw Parquet.

## 5. Memory and profile

- Prefer Arrow-backed types: `dtype_backend="pyarrow"` gave **4x less memory** than default dtypes **[measured]**.
- Read only needed columns (`columns=`, `usecols=`); partition large datasets by a date column (`pq.write_to_dataset`)
  when dashboards filter by date.
- Profile from Parquet with pyarrow compute or pandas on selected columns: row count, per-column null share, distinct count
  (approximate above a threshold), min/max/median, top-N categories (cap from settings, masked for personal-data columns),
  date span, duplicate-row count, per-column warnings (cast failures, mixed types, leading-zero ids, high null share).
- Write the profile as JSON in the `datasets.profile` column; it is what the harness shows to a model.

## 6. Excel specifics (U4)

See `messy-workbooks.md`. The engine rules: open normal mode for merged cells and tables only within the cell cap;
parse dates by cell type first and text second; keep ids as text; never trust a header row without scoring it.

python-calamine **[unmeasured]**; verify the API of the installed version before using it:

```python
# pandas >= 2.2 can use it directly; header=None keeps the raw grid for your own header detection
frames = pd.read_excel(path, sheet_name=None, header=None, engine="calamine")
# python-calamine also exposes sheet names, sheet state and grid data directly; check its docs for the exact names.
```

## 7. Parallelism (U5)

- **Across files**: more worker processes (Celery prefork `--concurrency`), one dataset per task. The simplest and safest
  scaling.
- **Across sheets of one workbook**: each sheet is independent, so parse in separate processes **[measured]** ~2x with 4.
  **Caution (unverified here):** Celery's prefork children are daemonic processes, and Python refuses to start child
  processes from a daemonic process, so `ProcessPoolExecutor` inside a Celery task can fail. Prefer a Celery `group` that
  fans out one task per sheet and a final task that merges (chord), or run the ingest worker with `--pool=solo` in several
  containers. Test whichever you pick in the real worker, not in a script.
- A child must **write its own Parquet and return a path and counts**, not return a large DataFrame (pickling costs).
- Inside one CSV, rely on pyarrow/Polars/DuckDB multithreading instead of your own threads.
- Always cap total parallelism by memory: `concurrency x peak memory per parse` below the container limit.

```python
def parse_sheet_task(path: str, sheet: str, out_path: str, limits: dict) -> dict:
    rows = read_sheet_rows(path, sheet, **limits)               # pure function, runs in its own process or task
    ...                                                         # resolve columns, write out_path (Parquet)
    return {"sheet": sheet, "parquet_path": out_path, "rows": len(rows) - 1}
```

## 8. Benchmarks (before choosing an engine)

Do this once per project with the user's real or representative files (not committed): 3 sizes (typical, large, largest
accepted) × formats × the candidate engines. Record wall time, peak RSS (`resource`/`psutil`, or the container's memory
metric), CPU time, and rows/s. Run each case three times and keep the median. Keep the script in `scripts/benchmarks/`
(a scratch script that the user did not ask to keep is deleted), keep results in the PR description, and re-run when
library versions change. Decide on measured numbers, not on this file's.
