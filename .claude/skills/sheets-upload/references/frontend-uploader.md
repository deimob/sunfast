# Frontend uploader (React 18)

Follows `AGENTS.md` 7-9: feedback only through `toast` (with `closeButton`), confirmations through the app dialog, shared
components from `components/common/` (`Button`, `Badge`, `StatusPill`, ...), `fetchJson` as the single HTTP boundary, no
hand-built form controls, no token-like `localStorage` keys. The logic below is plain JavaScript and is syntax-checked;
the JSX that renders it is described as a contract because it depends on the project's UI guide.

Section map: §1 and §3 are U2, §2 is U3.

## 1. Contract of the uploader component (U2)

| Piece | Behaviour |
|---|---|
| Drop zone + file button | Accepts one or several files. Checks **only for UX**: extension in `.csv .xls .xlsx` and size against `GET /api/datasets/limits`; the server decides again. Never hard-code limits or accepted sizes in the frontend |
| Rejections | A `toast.error` with the reason and the real limit from the server's answer; no `alert()` |
| One-shot upload (U1/U2) | `POST /api/datasets/uploads` as multipart through `fetchJson(..., { isFormData: true })`; the response gives `dataset_id` |
| Row per file | Name, size, a `StatusPill` (`uploading`, `queued`, `parsing`, `ready`, `failed`, `rejected`, `needs_review`), a progress bar from `progress_pct`, the stage name, **Cancel** while running, **Retry** after `failed`, **Delete** after a terminal state (dialog confirm) |
| Terminal states | `ready` → `toast.success` with a link to the dataset; `rejected`/`failed` → `toast.error` with the server's message and, in the row, the stage where it stopped; `needs_review` → opens the review dialog (`messy-workbooks.md` §3) |
| Warnings | A collapsible list of the dataset's warnings with counts (`leading_zeros_lost`, `cast_failures`, ...) |
| Accessibility | The drop zone is a labelled button, progress uses `role="progressbar"` with `aria-valuenow`, status changes are announced politely |
| Leaving the page | Uploads continue on the server; reopening shows the same rows from `GET /api/datasets` |

## 2. Chunked and resumable upload (U3)

```js
import { API_BASE, fetchJson } from '../services/api';

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');

async function sha256Hex(blob) {
  return hex(await crypto.subtle.digest('SHA-256', await blob.arrayBuffer()));
}

async function withRetry(task, { attempts, signal }) {
  let lastError;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (signal?.aborted) throw new DOMException('Upload canceled', 'AbortError');
    try {
      return await task();
    } catch (error) {
      if (error.name === 'AbortError' || (error.status >= 400 && error.status < 500 && error.status !== 429)) throw error;
      lastError = error;
      await new Promise((resolve) => setTimeout(resolve, 500 * 2 ** attempt)); // 0.5s, 1s, 2s, 4s
    }
  }
  throw lastError;
}

/**
 * Uploads `file` in the chunks the server asks for and resolves with { datasetId }.
 * The server chooses the chunk size, so the client cannot send tiny or giant chunks.
 */
export async function uploadInChunks(file, { signal, onProgress = () => {}, concurrency, attempts }) {
  const resumeKey = `sheets-upload:${file.name}:${file.size}:${file.lastModified}`;
  const saved = localStorage.getItem(resumeKey);

  let upload = null;
  if (saved) {
    try {
      upload = await fetchJson(`${API_BASE}/uploads/${saved}`, { signal });
    } catch {
      localStorage.removeItem(resumeKey); // expired or unknown: start again
    }
  }
  if (!upload || upload.status !== 'uploading') {
    upload = await fetchJson(`${API_BASE}/uploads`, {
      method: 'POST',
      body: JSON.stringify({ filename: file.name, size: file.size }),
      signal,
    });
    localStorage.setItem(resumeKey, upload.upload_id);
  }

  const { upload_id: id, chunk_size: chunkSize, total_chunks: total } = upload;
  const received = new Set(upload.received ?? []);
  const pending = [];
  for (let index = 0; index < total; index += 1) if (!received.has(index)) pending.push(index);

  let doneBytes = received.size * chunkSize;
  onProgress(Math.min(doneBytes / file.size, 1));

  const sendChunk = async (index) => {
    const blob = file.slice(index * chunkSize, Math.min((index + 1) * chunkSize, file.size));
    const digest = await sha256Hex(blob);
    await withRetry(
      () => fetchJson(`${API_BASE}/uploads/${id}/chunks/${index}`, {
        method: 'PUT',
        body: blob,
        isFormData: true, // skips the JSON content type; the body is raw bytes
        headers: { 'Content-Type': 'application/octet-stream', 'X-Chunk-Sha256': digest },
        signal,
      }),
      { attempts, signal },
    );
    doneBytes += blob.size;
    onProgress(Math.min(doneBytes / file.size, 1));
  };

  const queue = [...pending];
  const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
    while (queue.length) await sendChunk(queue.shift());
  });
  await Promise.all(workers);

  const done = await fetchJson(`${API_BASE}/uploads/${id}/complete`, { method: 'POST', signal });
  localStorage.removeItem(resumeKey);
  return { datasetId: done.dataset_id };
}
```

Notes:
- `concurrency` and `attempts` come from the server's limits response (`AGENTS.md` 16: no frontend fallbacks).
- A failed chunk that exhausts its attempts rejects the whole upload; the resume key stays so a retry continues from the
  server's list of received chunks.
- Cancel = `AbortController.abort()` plus `DELETE /api/uploads/{id}` and removing the resume key.
- `crypto.subtle.digest` hashes a chunk in memory (8 MiB is fine). The whole-file hash is computed by the server.
- `fetch` has no upload-progress events: progress moves per chunk. If smoother progress matters, send each chunk with
  `XMLHttpRequest` instead, but keep the same error translation as `fetchJson`.
- The resume key has no token-like words, so the project's `security.guard` test (which rejects `localStorage.setItem`
  with token-like names) stays green.

## 3. Status polling (U2)

```js
import { useEffect, useRef, useState } from 'react';
import { API_BASE, fetchJson } from '../services/api';

const TERMINAL = new Set(['ready', 'failed', 'rejected', 'canceled', 'expired', 'needs_review']);

/** Polls a dataset until it reaches a terminal state, backing off from 1.5 s to 5 s. */
export function useDatasetStatus(datasetId, { onTerminal } = {}) {
  const [dataset, setDataset] = useState(null);
  const onTerminalRef = useRef(onTerminal);
  onTerminalRef.current = onTerminal;

  useEffect(() => {
    if (!datasetId) return undefined;
    let cancelled = false;
    let timer;
    let delay = 1500;

    const tick = async () => {
      try {
        const next = await fetchJson(`${API_BASE}/datasets/${datasetId}`);
        if (cancelled) return;
        setDataset(next);
        if (TERMINAL.has(next.status)) {
          onTerminalRef.current?.(next);
          return;
        }
      } catch {
        if (cancelled) return;
        // a transient error keeps polling; fetchJson already ended the session on a rejected token
      }
      delay = Math.min(delay * 1.3, 5000);
      timer = setTimeout(tick, delay);
    };
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [datasetId]);

  return dataset;
}
```

- The terminal callback is where the screen shows its toast; the hook itself never renders anything.
- If the project already has live events (SSE or WebSocket), subscribe there instead and keep this hook as the fallback.
- Use `Spinner`, `StatusPill`, `Button` and the confirm dialog from `components/common/`; the style guard tests apply.
- Tests (Vitest): the hook stops on a terminal state, backs off, survives one failed request, and clears its timer on
  unmount; `uploadInChunks` with a fake `fetchJson` resumes from the received set, retries a 500 but not a 422, and
  aborts on cancel (`testing.md` §3).
