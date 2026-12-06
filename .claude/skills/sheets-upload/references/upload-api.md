# Upload API, state machine and workers

Sources: `recruitment-agent` (`admin_candidates.py` `_stream_upload_to_disk`, `docker-compose.yml` worker commands,
`core/celery_app.py` routing and `worker_prefetch_multiplier=1`, `admin-frontend/nginx.conf` limits),
`internal-comm-studio` audit (atomic claim, F-02/F-03), and my own measurements. Strings are English; use the
project's language. All lookups are by **owner user** (`owned_upload`, `owned_dataset`), and other users get `404`.

Section map: §1-3 U1, §4-6 U2, §7-8 U3, §9 U5.

## 1. Endpoints

| Method and path | Level | Purpose | Notes |
|---|---|---|---|
| `POST /api/datasets/uploads` | U1 | One-shot multipart upload of one file | `UploadFile`; returns `202 {dataset_id, status}` |
| `GET /api/datasets/{id}` | U1 | Status, stage, percentage, warnings, error, profile summary | owner only; never returns file paths |
| `GET /api/datasets` | U1 | List the owner's datasets, paged (`limit` ≤ 100) | |
| `DELETE /api/datasets/{id}` | U2 | Cancel a running job or delete a finished dataset and its files | deletes originals and Parquet |
| `POST /api/datasets/{id}/retry` | U2 | Re-enqueue a `failed` dataset | rejected/expired are not retryable |
| `GET /api/datasets/{id}/events` | U2 | SSE progress (optional) | same owner check |
| `POST /api/uploads` | U3 | Start a chunked upload | returns `upload_id`, `chunk_size`, `total_chunks`, `expires_at` |
| `PUT /api/uploads/{id}/chunks/{index}` | U3 | One chunk, raw bytes | header `X-Chunk-Sha256` |
| `GET /api/uploads/{id}` | U3 | Resume: `{upload_id, status, chunk_size, total_chunks, received: [indexes]}` | |
| `POST /api/uploads/{id}/complete` | U3 | Close the upload and enqueue the job | `202 {dataset_id}` |
| `GET /api/datasets/limits` | U1 | The accepted formats and the limits the UI shows and uses (max bytes, chunk concurrency, retry attempts) | read from settings; never hard-coded in the frontend |
| `DELETE /api/uploads/{id}` | U3 | Abort and remove parts | |
| `POST /api/datasets/{id}/mapping` | U4 | Confirm the parser's guesses (header row, sheets, column types) | §U4 in `messy-workbooks.md` |
| `POST /api/datasets/{id}/refresh` | U5 | Re-upload against an existing dataset | §9 |

Every route depends on `get_current_user`. Status codes: `202` accepted, `400` bad request body, `404` not yours or
missing, `409` wrong state (e.g. completing twice), `413` too large, `415` format not allowed, `422` validation,
`429` too many concurrent ingests for this user. Errors are `{code, message}` with stable codes (`file_too_large`,
`unsupported_format`, `file_encrypted`, `macros_not_allowed`, `too_many_rows`, `corrupt_file`, `parse_failed`).

## 2. Streaming to disk

**One-shot (U1).** With `UploadFile`, Starlette has already received and spooled the whole body before the handler runs,
so the size check below runs after receipt. The proxy limit is therefore the first line of defence: set
`client_max_body_size` slightly **above** the configured maximum (the sibling's 20m versus a 15 MB cap) and keep the
cap check in code. **[sibling]**

```python
CHUNK = 1024 * 1024


def stream_to_disk(upload: UploadFile, dest: str, max_bytes: int) -> tuple[int, str]:
    """Copy in 1 MiB steps, hash while writing, refuse past the cap and remove the partial file."""
    digest, written = hashlib.sha256(), 0
    try:
        with open(dest, "xb") as out:                      # "x": never overwrite an existing file
            while chunk := upload.file.read(CHUNK):
                written += len(chunk)
                if written > max_bytes:
                    raise IngestRejected("file_too_large", f"The file exceeds the {fmt_bytes(max_bytes)} limit.")
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        remove_quietly(dest)
        raise
    return written, digest.hexdigest()
```

- Destination: `storage_root()/uploads/{uuid4().hex}.bin` through the project's safe-path helper. The extension is **not**
  taken from the user's file; the detected kind (§1 of `parsing-engines.md`) is stored in the database.
- Store `original_name` (display only, length-capped, control characters stripped), `size_bytes`, `sha256`,
  `content_type_declared` (informational).
- Write to `*.part` and `os.replace()` to the final name when complete (atomic on one volume).
- `max_bytes` comes from settings (§3). Never import a constant.

**Chunk (U3).** Use the raw request stream; no multipart, no spooling, bounded per chunk:

```python
@router.put("/uploads/{upload_id}/chunks/{index}", status_code=200)
async def put_chunk(upload_id: str, index: int, request: Request,
                    x_chunk_sha256: str = Header(...), user=Depends(get_current_user), db=Depends(get_db)):
    up = owned_upload(db, upload_id, user)                       # 404 for other users
    require_state(up, {"uploading"})
    if not 0 <= index < up.total_chunks:
        raise api_error(422, "bad_chunk_index", "That chunk does not belong to this upload.")
    expected = up.chunk_size if index < up.total_chunks - 1 else up.size_declared - up.chunk_size * (up.total_chunks - 1)
    digest, written = hashlib.sha256(), 0
    path = upload_path(up.id)                                    # preallocated file, see init
    with open(path, "r+b") as f:
        f.seek(index * up.chunk_size)                            # offset write: chunks may arrive in any order
        async for part in request.stream():
            written += len(part)
            if written > expected:
                raise api_error(413, "chunk_too_large", "The chunk is larger than expected.")
            digest.update(part)
            f.write(part)
    if written != expected or digest.hexdigest() != x_chunk_sha256.lower():
        raise api_error(422, "chunk_corrupt", "The chunk arrived damaged. Send it again.")
    mark_chunk_received(db, up.id, index)                        # INSERT ... ON CONFLICT DO NOTHING
    return {"received": count_chunks(db, up.id)}
```

Init preallocates the file (`f.truncate(size_declared)`), so offset writes need no assembly step and are safe to run
concurrently for different indexes. Check the declared size against the cap **at init**, not only at the end.

## 3. Tables and settings

```python
class IngestSettings(Base):                 # one typed row, seeded insert-only; a missing value is an error
    __tablename__ = "ingest_settings"
    id = Column(Integer, primary_key=True)  # CHECK (id = 1)
    max_upload_bytes = Column(BigInteger, nullable=False)
    chunk_bytes = Column(Integer, nullable=False)
    max_rows = Column(Integer, nullable=False)
    max_columns = Column(Integer, nullable=False)
    max_sheets = Column(Integer, nullable=False)
    max_cells = Column(BigInteger, nullable=False)
    max_uncompressed_bytes = Column(BigInteger, nullable=False)
    max_zip_ratio = Column(Integer, nullable=False)
    upload_ttl_hours = Column(Integer, nullable=False)
    max_concurrent_ingests_per_user = Column(Integer, nullable=False)
    max_attempts = Column(SmallInteger, nullable=False)             # re-queues of a crashed job before it is `failed`
    type_min_ratio = Column(Numeric(3, 2), nullable=False)          # share of non-empty values that must parse to type a column
    header_min_margin = Column(Numeric(3, 2), nullable=False)       # header-row confidence below which U4 asks the user
    profile_top_n = Column(SmallInteger, nullable=False)
    profile_sample_values = Column(SmallInteger, nullable=False)
    upload_chunk_concurrency = Column(SmallInteger, nullable=False)  # sent to the client with the limits
    upload_chunk_attempts = Column(SmallInteger, nullable=False)
    retention_days_originals = Column(Integer, nullable=True)       # NULL = keep until the user deletes (a decision, not a default)


class Upload(Base):                          # only for chunked uploads (U3)
    __tablename__ = "uploads"
    id = Column(String(32), primary_key=True)                        # uuid4().hex
    owner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    original_name = Column(String(255), nullable=False)
    size_declared = Column(BigInteger, nullable=False)
    chunk_size = Column(Integer, nullable=False)
    total_chunks = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False)                      # uploading | completed | canceled | expired
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, nullable=False)


class UploadChunk(Base):
    __tablename__ = "upload_chunks"
    upload_id = Column(String(32), ForeignKey("uploads.id", ondelete="CASCADE"), primary_key=True)
    index = Column(Integer, primary_key=True)


class Dataset(Base):
    __tablename__ = "datasets"
    id = Column(Integer, primary_key=True)
    owner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    original_name = Column(String(255), nullable=False)
    kind = Column(String(8), nullable=True)                           # csv | xls | xlsx, set by content sniffing
    size_bytes = Column(BigInteger, nullable=False)
    sha256 = Column(String(64), nullable=True, index=True)
    storage_path = Column(String(300), nullable=False)               # original, relative to the storage root
    status = Column(String(16), nullable=False, index=True)
    stage = Column(String(24), nullable=True)
    progress_pct = Column(SmallInteger, nullable=False)
    lease_expires_at = Column(DateTime, nullable=True)               # crash recovery, §5
    attempts = Column(SmallInteger, nullable=False)
    error_code = Column(String(40), nullable=True)
    error_message = Column(String(500), nullable=True)               # fixed, human-readable; never an exception text
    warnings = Column(JSON, nullable=False)                          # list of {code, message, count}
    schema_fingerprint = Column(String(64), nullable=True)
    profile = Column(JSON, nullable=True)                            # per table: columns, types, nulls, ranges, pii_class
    tables = Column(JSON, nullable=True)                             # [{name, parquet_path, rows, columns}]
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
```

Per `AGENTS.md` 16, `progress_pct`, `attempts` and `warnings` are set explicitly by the code that creates the row (no
`server_default`); `require_ingest_settings(db)` raises `IngestSettingsMissing("max_upload_bytes")` naming the field.

## 4. State machine

```
uploading ─► uploaded ─► queued ─► validating ─► parsing ─► profiling ─► ready
    │            │          │          │            │           │
    └────────────┴──────────┴──────────┴────────────┴───────────┴──► failed (retryable)
                                       └──► rejected (the file is not acceptable; not retryable)
any non-terminal ──► canceled          uploading (past TTL) ──► expired
```

- Transitions are conditional `UPDATE ... WHERE status = :expected` and check `rowcount`; two workers or a double click
  can never both win. **[audit]** pattern from the sibling's own finding (F-02).
- `rejected` = a rule failed (format, macros, encrypted, limits, empty). `failed` = something broke (corrupt after
  passing validation, worker killed, disk full). The UI shows different advice.
- U4 adds `needs_review` between `profiling` and `ready` when the parser's guesses need the user's confirmation.

## 5. The worker task

```python
@celery_app.task(bind=True, name="ingest.run_dataset", acks_late=True, reject_on_worker_lost=True)
def run_dataset(self, dataset_id: int) -> None:
    with SessionLocal() as db:                                    # the task owns its session
        ds = claim(db, dataset_id)                                # queued -> validating, sets the lease; None if taken
        if ds is None:
            return                                                # idempotent: already running, done or canceled
        try:
            stage(db, ds, "validating", 5);  info = validate_original(ds)             # rejects raise IngestRejected
            stage(db, ds, "parsing", 20);    tables = parse_to_parquet(ds, info, progress=lambda p: tick(db, ds, 20 + int(p * 60)))
            stage(db, ds, "profiling", 85);  profile = profile_tables(tables)
            finish(db, ds, tables, profile)                       # -> ready, writes fingerprint, clears the lease
        except IngestRejected as exc:
            reject(db, ds, exc.code, exc.message)
        except IngestCanceled:
            cancel_cleanup(db, ds)
        except SoftTimeLimitExceeded:
            fail(db, ds, "timeout", "Reading the file took too long. Try a smaller file.")
        except Exception:
            logger.exception("ingest failed dataset=%s", ds.id)               # ids and counts only, never cell contents
            fail(db, ds, "parse_failed", "The file could not be read. Check that it is not damaged and try again.")
```

- **Claim with a lease** (`lease_expires_at = now + soft_time_limit + margin`). A periodic task re-queues datasets whose
  lease expired while still `validating/parsing/profiling` (worker died) up to `attempts` ≤ a settings value, then marks them
  `failed`. Parsing steps must be restartable: they delete their partial output first.
- **Cancellation** is cooperative: the parser checks `is_canceled(ds_id)` between batches and raises `IngestCanceled`.
- **Progress** writes are throttled (at most once per second and only on a change of at least 1 point) so progress does
  not hammer the database.
- A `finally` removes temporary files. Outputs are written to `*.tmp` and renamed on success.

## 6. Progress delivery and cleanup

- **Polling first** (`GET /api/datasets/{id}` every 1.5 s, backing off to 5 s). Simple, proxy-safe, enough for U2.
- **SSE** only if the project already has live events (the siblings publish through Redis with an owner-only audience);
  the stream sends `{status, stage, progress_pct, warnings_count}` and closes on a terminal state. The proxy needs the
  long read timeout the sibling uses for its stream location (`proxy_read_timeout 3600s`).
- **Cleanup tasks** (Celery beat, UTC): expire `uploading` rows past `expires_at` and remove their files; delete `*.part`
  and `*.tmp` older than the TTL; apply `retention_days_originals` when it is set; reconcile database rows whose files
  are missing (mark `failed` with a clear message) and files with no row (delete).

## 7. Chunked and resumable uploads (U3)

1. **Init** `POST /api/uploads {filename, size, sha256?}`: validate extension (UX-level), size ≤ `max_upload_bytes`, per-user
   concurrent limit, then create `Upload`, preallocate the file and return `{upload_id, chunk_size, total_chunks, expires_at}`.
   The **server** chooses `chunk_size` (settings), so the client cannot ask for 1-byte chunks or one giant chunk. Keep it below
   the proxy's `client_max_body_size` (for example 8 MiB under a 10 MiB limit).
2. **Dedupe**: if `sha256` is given and the same owner already has a `ready` dataset with that hash, answer
   `200 {duplicate_of: dataset_id}` and let the user choose to reuse it. The hash is **verified** again in the worker; a
   client-supplied hash is only a hint.
3. **Chunks** as in §2. Retried chunks are idempotent (`ON CONFLICT DO NOTHING`, same bytes overwrite the same offset).
4. **Resume**: `GET /api/uploads/{id}` returns the received indexes; the client sends only the rest.
5. **Complete**: require every index present and `size_declared` equal to the file size on disk, create the `Dataset`
   (`status="queued"`), mark the `Upload` `completed`, enqueue `run_dataset` **after the commit**, return `202`. The whole-file
   `sha256` is computed in the worker's `validating` stage (one sequential read), not in the API process.
6. **Abort/expiry** removes the file and rows.

## 8. Queue, pool, proxy and compose settings (U3)

```python
# celery_app.py: a separate queue so slow parsing never starves other tasks (the sibling routes by module)
task_routes = {"src.workers.ingest_tasks.*": {"queue": "ingest_queue"}}
worker_prefetch_multiplier = 1                   # [sibling] one task at a time per process
task_acks_late = True
task_soft_time_limit = int(require_env("INGEST_SOFT_TIME_LIMIT_S"))    # required, no default in code
task_time_limit = int(require_env("INGEST_HARD_TIME_LIMIT_S"))         # a few seconds above the soft limit
worker_max_tasks_per_child = int(require_env("INGEST_MAX_TASKS_PER_CHILD"))   # recycle processes to release memory
```

```yaml
# docker-compose.yml: parsing is CPU- and memory-bound: prefork pool, low concurrency, hard memory limit
ingest-worker:
  command: celery -A src.core.celery_app worker -n ingest_worker@%h -Q ingest_queue --pool=prefork --concurrency=${INGEST_CONCURRENCY?}
  deploy:
    resources:
      limits: { cpus: "${INGEST_CPUS?}", memory: "${INGEST_MEMORY?}" }
```

The siblings run I/O-bound work with `--pool=threads` or `--pool=solo`; that is fine for API calls and **wrong for parsing**
(GIL; **measured** above). Size `concurrency x peak memory per parse` below the container limit. Peak memory per parse is
measured with the largest accepted file, not guessed.

nginx (`AGENTS.md` 11: never weaken the security headers; add only size and buffering directives):

```nginx
client_max_body_size 1m;                         # server default stays small
location /api/datasets/uploads { client_max_body_size <max_upload + 1m>; proxy_read_timeout 300s; }   # U1 only
location ~ ^/api/uploads/[^/]+/chunks/ { client_max_body_size <chunk_bytes + 64k>; proxy_request_buffering off; proxy_read_timeout 120s; }
```

## 9. Re-upload, refresh and versions (U5)

- A dataset is a **lineage**: `dataset_versions(dataset_id, version, upload sha256, schema_fingerprint, tables, created_at)`;
  dashboards pin a version and offer "update to latest".
- **Fingerprint** = sha256 of the normalised column names and inferred types per table (order-insensitive for columns).
  Same fingerprint on a re-upload → the new version is created with no questions and dashboards can refresh without a model call.
- **Different fingerprint** → compute a diff (added, removed, renamed-looking columns by similarity, type changes) and put the
  dataset in `needs_review`; the user confirms the mapping. Nothing is applied silently.
- **Append mode** (optional): same fingerprint, new rows only; dedupe by a user-chosen key; otherwise append is refused.
- Deleting a dataset removes originals, Parquet and profile, and its versions unless a dashboard still pins them (then
  `409` listing which).
