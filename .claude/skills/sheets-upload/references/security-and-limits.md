# Security and limits

Grounded in `AGENTS.md` directives 11-13 and 16, the sibling's upload route (size cap while streaming, content-type
guessing it should not copy), and the zip behaviour measured while writing this skill. Uploads are the highest-risk input
of the product: files are chosen by users, parsed by large libraries, and their text may later reach a model.

Section map: §1-3 U1, §4-6 U2 onward (read §4-6 when the level touches storage, exports or retention).

## 1. Content validation (never the name or `Content-Type`)

```python
import zipfile

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")        # .xls, and also an encrypted .xlsx (see below)
ZIP_MAGIC = b"PK\x03\x04"


class Rejected(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code, self.message = code, message


def check_zip(path: str, *, max_entries: int, max_uncompressed: int, max_ratio: int) -> set[str]:
    """Reject archive tricks and anything that is not a plain, macro-free spreadsheet package. Nothing is extracted."""
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Rejected("corrupt_file", "The file is damaged or is not a valid Excel file.")
    with zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise Rejected("corrupt_file", "The file has an unusual structure and cannot be read.")
        total = sum(i.file_size for i in infos)
        packed = sum(i.compress_size for i in infos) or 1
        if total > max_uncompressed:
            raise Rejected("file_too_large_unpacked", "The file is too large once unpacked.")
        if total / packed > max_ratio:
            raise Rejected("suspicious_compression", "The file looks like a compression bomb and was rejected.")
        names = {i.filename for i in infos}
    if any(n.startswith("/") or ".." in n.split("/") for n in names):
        raise Rejected("corrupt_file", "The file has an unusual structure and cannot be read.")
    if "xl/vbaProject.bin" in names:
        raise Rejected("macros_not_allowed", "Files with macros are not accepted. Save the workbook as .xlsx and try again.")
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise Rejected("unsupported_format", "That file is not an Excel workbook.")
    return names


def detect_kind(path: str, *, max_entries: int, max_uncompressed: int, max_ratio: int) -> str:
    """-> 'xlsx' | 'xls' | 'csv'. CSV is the fallback and is validated as text by sniff_text (parsing-engines.md)."""
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(ZIP_MAGIC):
        check_zip(path, max_entries=max_entries, max_uncompressed=max_uncompressed, max_ratio=max_ratio)
        return "xlsx"
    if head == OLE_MAGIC:
        return "xls"
    return "csv"
```

- **Measured:** a 195 KB zip that declares 200 MB of content has a ratio of about 1,029x, which `check_zip` rejects with
  `max_ratio` in the low hundreds. Directory sizes are *declared* by the file and a crafted archive can lie, so this
  check is a first line only. Defence in depth: the worker's memory and time limits (`upload-api.md` §8), and when you read
  a zip part yourself, read with a byte cap (`zf.open(name).read(limit + 1)`).
- `PK` files that are not workbooks (a docx, a jar) fail on the missing `xl/workbook.xml`. An `.xlsx` renamed `.csv` is
  detected as xlsx; a text file renamed `.xlsx` is detected as csv. Report the **detected** kind to the user ("this looks
  like a CSV file").
- **Password-protected xlsx** is an OLE file, so `detect_kind` returns `xls`. When the reader fails on an "xls", answer
  `file_encrypted` ("The file is protected or damaged. Remove the password and try again") rather than "corrupt".
  **[unmeasured]** (olefile can list the `EncryptedPackage` stream to be exact.)
- **Macros**: `.xlsm` is not in the accepted formats and `vbaProject.bin` rejects a macro-bearing file even when renamed.
  A legacy `.xls` can carry macros; the readers do not execute them, and accepting `.xls` at all is the user's decision
  (it is in the requested formats); record the risk in the PR.
- **External links** (`xl/externalLinks/*`): never followed; open with `keep_links=False`; warn that linked values are
  cached values. Never resolve a path or URL found in a file.
- Reject empty files (`size == 0`), files with only a header, and sheets over the caps with specific codes.

## 2. XML and library hardening

- Install **`defusedxml`**; openpyxl uses it when present to defend against entity-expansion attacks. Pin it and the
  parsers with upper bounds and test the pins (the siblings' `security_config/test_dependency_pins.py` pattern).
- Parse in the worker only, as a non-root user, with a memory limit, a soft and a hard time limit, and a temp directory
  that only the worker can write.
- Keep parsers current: spreadsheet libraries are a recurring source of CVEs. Add them to dependency audit in CI.
- Optional, a project decision: scan with ClamAV before `validating` when files are shared between users.

## 3. Limits (data, per `AGENTS.md` 16)

All values live in the `ingest_settings` table (`upload-api.md` §3), except the two Celery time limits, which the worker
reads at start from required environment variables (`upload-api.md` §8). A missing value raises
`IngestSettingsMissing(<field>)`. Suggested rows to ask the user about (no defaults in code):

| Setting | Guards against | Where enforced |
|---|---|---|
| `max_upload_bytes` | disk and bandwidth abuse | init (declared), while streaming, proxy limit slightly above |
| `chunk_bytes` | memory per request, proxy limits | server chooses at init |
| `max_uncompressed_bytes`, `max_zip_ratio`, entry count | zip bombs | `check_zip` |
| `max_rows`, `max_columns`, `max_sheets`, `max_cells` | memory and time | streaming reader, per batch |
| `type_min_ratio` | silently mis-typed columns | `infer_plan` |
| `profile_top_n`, `profile_sample_values` | profile size, personal data in the profile | profiler |
| `upload_ttl_hours` | abandoned uploads | beat cleanup |
| `max_concurrent_ingests_per_user` | one user starving the queue | init, `429` |
| `max_datasets_per_user`, `max_total_bytes_per_user` | storage growth | init, `409`/`413` |
| `max_attempts` | endless re-queues of a crashing file | lease recovery task |
| `INGEST_SOFT_TIME_LIMIT_S`, `INGEST_HARD_TIME_LIMIT_S` (environment, required) | stuck parses | Celery worker config |
| `retention_days_originals` | keeping data forever | cleanup task |

Error messages **quote the configured value** ("The file exceeds the 100 MB limit"). The frontend reads the limits from an
endpoint (`GET /api/datasets/limits`) and never hard-codes them.

## 4. Untrusted content and the model

- Cell text and headers are **data, never instructions**. They can contain text that looks like a system prompt. When any
  of it reaches a tool result, send it as quoted data with a clear label, cap each value's length, strip control
  characters, and never place it in the system prompt.
- The model sees the **profile and aggregates** (`harness-builder`): column names, types, null shares, ranges, top-N
  categories. Top-N values of **personal-data** columns are not included; counts and types are.
- Never pass cell content to `eval`, `exec`, `pd.eval`, `DataFrame.query`, `numexpr`, SQL string formatting, shell
  commands or file paths. A tree-scan test fails on those calls under `src/`.
- Column names go into SQL only as quoted identifiers from the stored schema, never from the request.

```python
import re

_PATTERNS = {
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    "phone": re.compile(r"^\+?\d[\d\s().-]{8,}$"),
    "curp": re.compile(r"^[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d$"),     # example for Mexico; the set is a project decision
    "rfc": re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$"),
}
_NAME_HINTS = re.compile(r"(nombre|name|correo|email|tel|phone|curp|rfc|direcci|address|nacimiento|birth|salario|salary)", re.I)


def classify_column(name: str, sample: list[str]) -> str:
    """-> 'personal' | 'identifier' | 'none'. A heuristic: it only ever makes the system more careful."""
    values = [v.strip() for v in sample if v and v.strip()][:200]
    hits = {k for k, p in _PATTERNS.items() if values and sum(bool(p.match(v)) for v in values) / len(values) > 0.3}
    if hits & {"email", "phone", "curp", "rfc"} or _NAME_HINTS.search(name):
        return "personal"
    if values and len(set(values)) == len(values) and len(values) > 20:
        return "identifier"
    return "none"
```

Store `pii_class` per column in the profile; an admin may override it. Personal columns cannot be a dashboard dimension or
a table column unless enabled for that dataset (dashboards profile validator).

## 5. Exports and downloads

- Anything written back to a spreadsheet or CSV neutralises **formula injection**: a text cell that starts with `=`, `+`,
  `-`, `@`, tab or carriage return gets a leading apostrophe or is stored as an explicit string type.

```python
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    return "'" + value if isinstance(value, str) and value.startswith(_FORMULA_START) else value
```

- Original files are downloaded only through an owner-checked route with `Content-Disposition: attachment`, a
  server-chosen file name, and `X-Content-Type-Options: nosniff`; never served from a static mount.
- Never return storage paths. Never log file contents or cell values; log ids, kind, sizes, counts and codes.

## 6. Ownership, retention and deletion

- Every dataset and upload lookup is by owner (`owned_dataset(db, id, user)` → `404` for others); the route inventory test
  covers the new routes.
- Rate limit the init and upload routes per user (the login rate-limit pattern in `login-systems`), return `429`.
- Retention is explicit: `retention_days_originals` (NULL = until the user deletes) and a decision on how long parsed data
  lives. A cleanup task applies it and writes an audit event. Deleting a dataset removes the original, the Parquet files
  and the profile; the response lists any dashboard that pins it (`409`) instead of deleting silently.
- Deletion of a user deletes or reassigns their datasets by an explicit rule, never an orphaned file.
- Temporary files (`*.part`, `*.tmp`, raw Parquet from failed runs) are removed by the worker's `finally` and by the
  cleanup task.
