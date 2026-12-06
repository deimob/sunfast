# Messy workbooks (U4)

The complex scenarios. Real spreadsheets are made by people: titles above the table, merged cells, totals in the middle,
codes stored as numbers, dates as text. The rule for all of it: **detect with code, handle deterministically, tell the
user what was assumed, and ask only when confidence is low.** Nothing is dropped, converted or "fixed" silently.

Tags: **[measured]** I ran it (see `parsing-engines.md` header for the conditions). **[unmeasured]** from documented
behaviour; verify on the installed library version. Thresholds below are starting points to tune with fixtures
(`testing.md`), and live in settings (`AGENTS.md` 16).

## 1. Catalogue

| Problem | Detect | Handle | Ask the user when |
|---|---|---|---|
| Title/notes rows above the table | header-row score (§2) | skip rows above; record `header_row` and the skipped text | margin between best and second best score is small |
| Header not on the first row | same | same | same |
| Two-level headers (group + name) | row above header is sparse, mostly merged/blank-filled | join with ` / ` | always show the result in review |
| Duplicate or empty headers | `unique_headers` | `Total`, `Total_2`, `column_3` | never (just report) |
| Merged cells in the header | `NaN` runs in header row after read; `merged_cells` in normal mode | forward-fill across the merge | review |
| Merged category cells down a column | first cell filled, the rest empty in a text column | forward-fill, mark column `filled_down` | review |
| Totals/subtotals rows (`Total`, `Subtotal`, `Grand total`) | label in first text column + numeric sums | **flag**, exclude only after confirmation | always, because dashboards would double count |
| Repeated header rows (pasted reports) | row equals the header | drop, count, warn | never |
| Units row under the header (`(MXN)`, `kg`) | text row where data columns are numeric | keep as column metadata, drop from data | review |
| Several tables on one sheet | blocks separated by 2+ empty rows/columns | one table per block, named by nearest title above | always |
| Hidden sheets | `sheet_state != "visible"` **[measured]** | skip, list in the profile | user wants them |
| Hidden rows/columns, filters | not exposed in read-only mode (**[unmeasured]**; verify) | include and say so | never |
| Formulas without cached values | cell `None` where the file has formulas **[measured]** | read as empty; warn with the sheet and count | always (the numbers are missing) |
| Formula errors (`#N/A`, `#DIV/0!`, `#REF!`) | string cells starting with `#` and ending `!`/`?`/`A` | null, counted per column | never |
| Inflated used range | `calculate_dimension()` far above real data **[measured]** | stop after `max_empty_run` empty rows | never |
| Dates as real dates | cell type datetime | keep; `wb.epoch` says 1900 or 1904 **[measured]** | never |
| Dates as text | ≥ `min_ratio` of a column parse with a candidate format | use that format; if `dd/mm` and `mm/dd` both fit, it is ambiguous | ambiguous: ask (show 3 values and both readings) |
| Dates as serial numbers in a number column | column name or neighbours are dates, values in 20,000-60,000 | offer conversion | always |
| Time-only and duration cells | `datetime.time`, `timedelta` | keep as time/duration | never |
| Numbers as text (`"1,234.50"`, `"$ 1,000"`, `"15%"`, `"(500)"`) | `clean_number` regex | cast with counted failures; `(500)` is -500 **[measured]** | decimal separator unclear |
| Decimal comma (`1.234,50`) | `,` followed by 1-2 digits at the end, `.` as thousands | locale from the brand record | locale unknown |
| Ids, postal codes, phones as numbers | numeric column named like an id or all values the same length | text; zeros are lost if Excel stored a number: warn **[measured]** that leading zeros are gone from numeric cells | always when zeros look missing |
| Leading zeros in text | `^0\d+$` | whole column stays text **[measured]** | never |
| Very long ids (> 15 digits) | float with `abs(v) > 1e15` | warn: Excel stores 15 significant digits, the rest is lost | always |
| Percent cells | number format `%` stores 0.15 for 15% | keep the fraction, mark `unit="percent"` | review |
| Booleans as text (`Sí/No`, `1/0`, `TRUE`) | two distinct values | offer boolean | review |
| Mixed types in one column | `resolve_column` mixed count **[measured]** | text, report minority count and examples | when the minority is more than a threshold |
| Free-text categories with variants (`MTY`, `mty`, `Monterrey`) | case/space-insensitive duplicates | **suggest** a mapping, never apply silently | review |
| Wide "pivoted" data (months as columns) | ≥ 3 column names parse as dates or periods | offer unpivot (period, value) | always: it changes the shape |
| Merged "title" cells inside data | one filled cell across a row | treat as section header; forward-fill into a `section` column | review |
| Images, charts, pivot tables, comments | not in cell values | ignore; list in the profile | never |
| Control and non-breaking characters | regex over cell text | strip `\x00-\x1f` except tab/newline in text, replace `\xa0` | never |
| Trailing delimiter in CSV (empty last column) | header ends with an empty name | drop the empty column, count | never |
| `sep=;` first line in CSV (Excel hint) | first line matches `^sep=.$` | use it, skip the line | never |
| Ragged CSV rows | `invalid_row_handler` **[measured]** | skip, count, warn with the first row numbers | when many |
| Encoding | `sniff_text`; cp1252 vs cp1250 differ **[measured]** | decode with the winner; keep the original | non-ASCII present: show the decoded sample |

## 2. Header detection

A starting heuristic (tune with fixtures). Score each of the first 30 rows and pick the best; the margin over the second
best is the confidence.

```python
import datetime as dt
import re

_NUMERIC_TEXT = re.compile(r"[\d.,%$()\-\s]+")


def _filled(row):
    return [c for c in row if c is not None and not (isinstance(c, str) and not c.strip())]


def score_header(rows: list[list], i: int, look: int = 5) -> float:
    cells = _filled(rows[i])
    if len(cells) < 2:
        return 0.0
    filled = len(cells) / max(len(rows[i]), 1)
    textlike = sum(isinstance(c, str) and not _NUMERIC_TEXT.fullmatch(c) for c in cells) / len(cells)
    unique = len({str(c).strip().lower() for c in cells}) / len(cells)
    below = [_filled(r) for r in rows[i + 1:i + 1 + look] if _filled(r)]
    contrast = 0.0
    if below:
        contrast = sum(
            sum(isinstance(c, (int, float, dt.date, dt.datetime)) and not isinstance(c, bool) for c in r) / len(r)
            for r in below
        ) / len(below)
    return 0.35 * filled + 0.25 * textlike + 0.2 * unique + 0.2 * contrast


def pick_header(rows: list[list], max_scan: int = 30) -> tuple[int, float, float]:
    """-> (row index, score, margin over the runner-up). A small margin means: ask the user."""
    scores = sorted(((score_header(rows, i), i) for i in range(min(max_scan, len(rows)))), reverse=True)
    best = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0
    return best[1], best[0], best[0] - second
```

Several tables on one sheet: split the grid into blocks of non-empty rows/columns separated by two or more empty
rows/columns; each block with at least two rows and two columns is a candidate table, named by the nearest text cell
above it. Run `pick_header` per block. This is U4's biggest piece: build it behind the review step and with fixtures
first.

## 3. The review step (the only time the user is asked)

When any item above says "ask", or confidence is below the settings threshold, the dataset goes to `needs_review`
instead of `ready`, and `GET /api/datasets/{id}` returns a review payload:

```json
{
  "status": "needs_review",
  "tables": [{
    "sheet": "Ventas", "range": "A4:H1200", "header_row": 4, "skipped_rows": ["Reporte mensual", "Enero-Marzo"],
    "columns": [
      {"name": "Código postal", "guess": "text", "reason": "leading zeros", "alternatives": ["integer"], "examples": ["01010", "00501"]},
      {"name": "Fecha", "guess": "date", "format": "dd/mm/yyyy", "ambiguous": true, "readings": {"dd/mm": "03/04 = 3 April", "mm/dd": "03/04 = 4 March"}}
    ],
    "flags": [{"code": "totals_row", "row": 1200, "text": "Total", "action": "exclude?"}]
  }],
  "questions": [
    {"id": "t1.dates", "text": "How should we read dates like 03/04/2026?", "options": ["dd/mm", "mm/dd"]}
  ]
}
```

- `POST /api/datasets/{id}/mapping` sends the answers; the worker resumes from `parsing` with the confirmed mapping.
- Store the confirmed mapping with the dataset version. A **refresh** (`upload-api.md` §9) with the same fingerprint reuses
  it, so the user is not asked again.
- Ask the smallest number of questions; group them; show real examples from the file; use the project's language; use
  toasts for results and a dialog (not `alert`) for the review (`AGENTS.md` 7).
- Anything not confirmed keeps its safe default (text, not dropped, not excluded).
- Never let a model decide the mapping. If a model assists (suggesting category merges, or a column name), it only
  proposes, through a typed schema validated by code, and the user confirms.

## 4. What the profile must say about it

Every assumption becomes a structured warning on the dataset (`{code, message, count, examples}`), for example
`formulas_without_values`, `leading_zeros_lost`, `rows_skipped`, `totals_row_excluded`, `date_format_assumed`,
`mixed_types`, `cast_failures`, `hidden_sheets_skipped`. The dashboard harness shows them next to the numbers they affect,
so no chart looks authoritative on top of an unconfirmed guess.
