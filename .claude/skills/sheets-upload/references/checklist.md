# Pre-merge checklist: sheet uploads

Tick every line or write why it does not apply in the PR description.

## Upload route
- [ ] The route only streams to disk, checks size, records the upload and enqueues a job; nothing is parsed in the API process
- [ ] The size cap is enforced while streaming and at init (chunked); the partial file is removed on every failure path
- [ ] Limits come from the settings table; a missing one is an error naming it; messages quote the real configured value; no frontend fallback
- [ ] Proxy limits sit slightly above the cap (one-shot) or above the chunk size (chunked); security headers untouched
- [ ] Files are stored under random names outside any static mount; the user's file name is display metadata only
- [ ] Every route has an auth dependency and an owner check (`404` for other users); the route inventory lists them
- [ ] Per-user concurrency and storage limits return `429`/`413`/`409` with stable `{code, message}`

## Validation
- [ ] Format decided by content (magic bytes, zip structure), not by name or `Content-Type`
- [ ] Zip entry count, declared uncompressed size and compression ratio checked; macros, external links and path tricks rejected
- [ ] Encrypted files get a clear message; unsupported formats name the detected kind
- [ ] `defusedxml` installed; parsers pinned with upper bounds; dependency pins tested

## Parsing
- [ ] CSV is read as text first; types are inferred from a sample and cast with **counted** failures
- [ ] Ids, codes, postal codes and phones stay text; leading zeros preserved; values lost by Excel are warned about
- [ ] Encoding, delimiter, ragged rows, BOM, trailing delimiter and quoted newlines are handled and reported
- [ ] Excel: cached values only, never evaluated; formulas without cached values warned; inflated ranges bounded; hidden sheets listed
- [ ] Memory is bounded (streaming or chunking, row/column/cell caps); the worker has a memory limit and recycles processes
- [ ] No parallelism claim without a measurement; threads are not used for pure-Python parsers; the pool matches the Celery setup in use
- [ ] Output is typed Parquet plus a profile; the profile excludes top values of personal-data columns

## Jobs
- [ ] Persisted state machine; transitions are conditional updates; a second run of the same job is a no-op
- [ ] Leases and attempts recover crashed jobs; cancel is cooperative; partial output is cleaned up
- [ ] Progress is throttled and monotonic; every terminal state has a message a person can act on
- [ ] Dedicated queue and prefork pool for parsing; concurrency x peak memory below the container limit
- [ ] Cleanup tasks for expired uploads, temp files, retention; timestamps are UTC from the project clock

## Messy files (U4)
- [ ] Assumptions become structured warnings; nothing is dropped, excluded or re-typed silently
- [ ] Ambiguity (dates, header row, totals rows, wide data) goes to `needs_review`; the confirmed mapping is stored and reused
- [ ] A model never decides the mapping; if one assists, its output is a typed proposal validated by code and confirmed by the user

## Security and privacy
- [ ] Cell and header text are treated as untrusted data; no dynamic evaluation; tree-scan test passes
- [ ] Exports neutralise formula injection; downloads are owner-checked attachments with `nosniff`
- [ ] Logs contain ids, sizes, counts and codes, never cell values
- [ ] Retention and deletion are explicit; deleting a dataset removes original, Parquet and profile (and reports dashboards that pin it)
- [ ] Personal-data classification recorded per column and respected by the dashboards harness

## Frontend
- [ ] Limits and accepted formats read from the server; client checks are UX only
- [ ] Toasts with `closeButton`, no `alert()`/`confirm()`; shared components; `fetchJson` is the only HTTP boundary
- [ ] Chunk upload resumes, retries transient errors, does not retry 4xx, cancels cleanly; resume key has no token-like name
- [ ] Polling stops on a terminal state and clears its timer; warnings are visible next to the dataset

## Tests and docs
- [ ] Fixtures are generated in code; no customer file in the repository
- [ ] Unit tests for parsers, API/worker tests for the state machine, chunk tests (U3), review tests (U4), slow performance tests (U5)
- [ ] Targeted tests run; the security suites run because routes/uploads/parsing changed
- [ ] Benchmarks recorded for any engine choice or version change
- [ ] User guide (formats, limits, what happens with messy files) and ops notes (queue, memory, proxy) updated
