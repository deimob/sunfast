# Profile: dashboards from uploaded Excel/CSV files **[proposal]**

**Status: proposal.** No sibling project implements this. It applies the contract in `harness-contract.md` (the same
principles the image harness follows: *the model fills a typed spec, code computes and renders, the model sees its
preview*) to tabular data. Confirm the open decisions in §10 with the user before H1. Tags: **[sibling pattern]** =
the same mechanism exists in the image harness; **[proposal]** = new here.

Goal: *consistent* dashboards. The same kind of data always produces the same look, the same chart rules and the
same number formats, and **every number on screen is computed by code from the uploaded data**.

## 1. Profile card

| Item | Dashboard harness |
|---|---|
| Artifact | A dashboard: ordered tiles (KPI, bar, line, area, pie, table...) on a layout template, drawn from a **render model** (JSON with resolved numbers). **Decided:** an interactive HTML dashboard drawn with Recharts, and a **single-chart view** (each chart opens alone on its own page) |
| Spec | `DashboardSpec`: `template_id`, `title`, `dataset_ref`, `filters`, `tiles[]` with stable ids (see §3) |
| Deterministic inputs | The uploaded workbook, parsed into normalised tables; a **profile** per table (types, nulls, distinct counts, ranges, date span, PII class) |
| Validator | every column reference exists; aggregation compatible with the column type; chart rules (max categories, time grain vs date span); tile count per layout; no numeric literals typed by the model; PII policy |
| Renderer | query engine computes each tile; chart registry + layout templates + design tokens draw it |
| Feedback signal | per-tile computed aggregates + warnings (empty tile, truncated categories, nulls, scale problems); plus a preview image of the dashboard once a headless browser is adopted (§5.1) |
| Human approval | publishing, sharing and e-mailing a dashboard are human routes, never tools |
| Evals | synthetic workbooks with known answers and traps (§9) |
| Forbidden to the model | typing a number into the artifact, writing SQL/expressions/code, reading raw rows of PII columns, choosing colours or fonts, using a column that does not exist |

## 2. Ingest (deterministic, no model) **[proposal]**

1. **Upload checks**: size cap, extension *and* content signature (xlsx is a zip, csv is text), uncompressed-size and
   entry-count limits (zip bombs), sheet/row/column caps, reject password-protected files with a clear message.
   Never execute macros (`.xlsm` content is ignored or the type is rejected); never follow external links; read
   cached formula values (`data_only=True`), never evaluate formulas.
2. **Store** the original content-addressed (`sha256`), per-user, deleted with its owner/session; keep a retention
   decision explicit (do not keep data indefinitely by default).
3. **Normalise** each sheet into a table: detect the header row (first dense row; ask the user when ambiguous), trim,
   de-duplicate header names deterministically (`Total`, `Total_2`), drop fully empty rows/columns, unmerge cells,
   skip hidden sheets unless asked, keep original names plus a stable `column_id`.
4. **Infer types** per column with a confidence: `integer`, `decimal`, `currency` (strings like `$1,234.00`),
   `percent`, `date` (also text dates and Excel serials), `datetime`, `category`, `id`, `boolean`, `text`. Keep the
   raw column too. Ambiguous cases become **warnings in the profile** for the model and the user to see.
5. **Profile**: row count, null %, distinct count, min/max/median for numbers and dates, top-N values with counts for
   categories (capped, masked for PII columns), detected hierarchies (e.g. state → city), duplicate-row count.
6. **PII classification** per column from name patterns and value patterns (e-mail, phone, national id, full name,
   birth date, address): `pii_class` ∈ `none | identifier | personal`. Recorded in the profile.
7. **Schema fingerprint** = hash of normalised column names + inferred types, used for refresh (§7).

## 3. The spec **[proposal]**

```json
{
  "template_id": "kpi_row_3_chart_2col",
  "title": "Ventas por sucursal, 2026",
  "dataset_ref": {"dataset_id": "ds_01", "table": "Ventas"},
  "filters": [{"column": "Año", "op": "eq", "value": 2026}],
  "tiles": [
    {"id": "t1", "type": "kpi", "title": "Ventas totales",
     "measure": {"column": "Importe", "agg": "sum"}, "format": "currency"},
    {"id": "t2", "type": "bar", "title": "Ventas por sucursal",
     "measure": {"column": "Importe", "agg": "sum"}, "dimension": "Sucursal",
     "sort": "desc", "top_n": 10, "format": "currency"},
    {"id": "t3", "type": "line", "title": "Tendencia mensual",
     "measure": {"column": "Importe", "agg": "sum"}, "dimension": "Fecha", "time_grain": "month"}
  ]
}
```

- Pydantic with `extra="forbid"`. Enums for `type`, `agg` (`sum|avg|count|distinct|min|max|median`), `op`
  (`eq|ne|in|gt|gte|lt|lte|between|is_null|not_null`), `time_grain`, `sort`, `format`.
- **No free expressions.** Derived metrics come from a small registry the model selects by id (`ratio(a, b)`,
  `change_vs_previous_period`, `share_of_total`), each with typed arguments.
- Tiles have **stable ids** and are addressed by id. Slot positions come from the layout template, never coordinates.
- **Free text** (titles, notes) may not contain digits that look like data. A validator rejects numeric literals, or the
  prompt asks for tokens such as `{t1.value}` that code resolves, the same idea as the image harness's placeholder
  check. Insights shown to the user (top mover, biggest change) are computed by code; the model chooses which to show.
- Colours, fonts, spacing and number formats are **design tokens** in one module (palette order for series, categorical
  colours mapped by value so the same category has the same colour in every tile, locale for dates and currency).

## 4. Validator rules **[proposal]**

| Rule | Kind |
|---|---|
| unknown column / table / template / tile type | error (list the valid names) |
| `sum`/`avg` on a non-numeric column; `time_grain` on a non-date column; grain finer than the data allows | error |
| dimension cardinality above the chart's limit (pie > 6, bar > `top_n` ≤ 15, line > 1 series per tile) | error with the fix ("usa top_n" / "agrupa") |
| tile count above the layout's slots, duplicate tile (same measure + dimension + type) | error |
| `personal` PII column used as dimension or shown in a table | error unless an admin enabled it for this dataset |
| numeric literal in free text | error |
| filter leaves zero rows; tile result is empty or one point only | warning |
| null share of a used column above a threshold; mixed units or currencies in one measure | warning |
| outliers dominating the scale (log or capped axis suggested) | warning |
| long category labels truncated; legend overflow | warning from the renderer's measurement |

Validate against the **profile**, not by running arbitrary queries; then execute with a row limit and a timeout.

## 5. Query engine and renderer **[proposal]**

- A deterministic query layer (pandas or DuckDB; choose in §10) turns each tile spec into a typed result. SQL is
  **generated by code from the spec** with parameter binding; the model never writes it.
- Output: a **render model** JSON `{template, tiles: [{id, type, title, series, formatted_values, warnings}], tokens_version}`.
  The renderer is a pure function of the render model, so snapshots are stable. **[sibling pattern]**
- Chart registry: one module per chart type with its rules (axis formatting, label truncation, legend placement,
  null handling, sort). A new chart type is one module + a registry entry + a golden snapshot, with no edits to the loop.
- Layout templates: named grids (`kpi_row_3_chart_2col`, `kpi_row_4_table`, ...) with slot capacities.
- **Outputs (decided):** (1) an interactive HTML dashboard; (2) a **single-chart view**: any chart tile opens alone on
  its own page. There is no file export of a chart (no SVG/PNG/HTML download); do not add one unless the user asks.
  - Route: `/dashboards/:dashboardId/charts/:tileId` (optionally `?version=n`; default is the latest version). The tile
    id is the stable id from the spec (§3), so the link survives edits that do not remove the tile.
  - The page is the **same chart component** fed the **same render-model slice** for that tile (`render_model.tiles[id]`),
    with the same tokens and formatting, larger and with the chart's full interactivity (tooltip, legend toggles).
    It never recomputes or re-queries differently from the dashboard.
  - Same ownership check as the dashboard; a tile id that does not exist in that version returns 404. KPI and table tiles
    open the same way (a single-tile view); only chart types need to be supported first.
  - A link to a single chart is shared by a human through the app, never created or sent by a tool.
- **One renderer, one render model.** Whatever views exist (the dashboard, any single-chart view, the preview the model
  sees) must be drawn by the same chart code from the same render model. Two renderers drift apart and the
  dashboards stop being consistent.

### 5.1 Chart library

- **recruitment-agent uses Recharts `^2.15.4`** (`admin-frontend/src/components/dashboard/DashboardWidgets.jsx` and
  `TeamSection.jsx`) and hand-written SVG for its psychometric plots (`PsychometricChart.jsx`,
  `PsychometricSvgPlot.jsx`). internal-comm-studio has no chart library. Neither backend has a data or plotting stack
  (no pandas, openpyxl, DuckDB or matplotlib), so Excel ingest adds its own dependencies.
- **Decision (user): Recharts only.** No other chart library and no hand-drawn SVG for registry charts. One React
  component per chart type in a chart registry, styled only from the design tokens, with **fixed `width`/`height`** where
  a chart is snapshotted in tests (a `ResponsiveContainer` needs layout, which jsdom does not have).
- **Consequence to plan for, not yet decided:** Recharts draws only in a browser, so the preview image the model sees
  after each save (H2) needs a headless browser (for example Playwright) that loads the same viewer with the render
  model. Until that exists, H1 gives the model the per-tile computed aggregates and the code-measured warnings only,
  without an image. Decide at H2 whether the headless browser is worth its weight in the backend image.

## 6. Tools and loop numbers **[proposal]**

| Tool | Side effect | Returns to the model |
|---|---|---|
| `list_datasets` | read | datasets the user may use: id, name, tables, row counts |
| `profile_dataset(dataset_id, table?)` | read | the profile (§2.5): types, ranges, top categories, PII class, warnings. Never raw rows of PII columns |
| `inspect_column(name)` | read | distribution (histogram bins or top values with counts), aggregates only |
| `get_current_dashboard` | read | spec, per-tile aggregates, warnings (and a preview image if §5.1 adopts a headless browser) of the viewed (or latest) version |
| `save_dashboard` | creates version | `{spec_changes, change_summary, start_new?}`; returns per-tile aggregates + warnings + `renders_left` (+ preview image if available) |

`MAX_RENDERS_PER_TURN = 3`, step budget 10, preview 768 px wide. Only successful renders count. Warnings are a success
with the preview. Aggregates returned to the model are the **computed** values, so it can check that its title agrees
with the numbers (and say so to the user).

**Edits**: merge by tile id: `{"tiles": {"t2": {"top_n": 5}}}` updates, `{"tiles": {"$insert_after": "t2", "tile": {...}}}`
adds, `{"tiles": {"t3": null}}` removes. Do **not** replace the whole `tiles` list for a small change (unlike block
lists in the image spec). Everything else follows the image harness's merge rules (empty value removes, viewed version
is the base, `start_new` resets).

## 7. Versions, reproducibility and refresh **[proposal]**

- Each version stores: `spec`, `dataset_id` + file `sha256`, `schema_fingerprint`, render-model hash, preview path,
  warnings, `created_by`. It can be re-rendered byte-for-byte later.
- **Refresh with a new file whose fingerprint matches**: re-run the stored spec on the new data as a **new version** with
  no model call. This is what makes dashboards consistent over time.
- **Fingerprint differs** (added, removed or renamed columns): code computes the diff and proposes a column mapping
  (structured output from the model, validated by code); a human approves before a new version is created.
- Scheduled refreshes, if any, run in a worker and only for specs a person approved; they never publish by themselves.

## 8. Security and privacy **[proposal]**

- **Cell contents and headers are untrusted data, never instructions.** They can contain prompt injection. Tool
  results wrap them as quoted data, cap lengths, strip control characters; the model has no network or file tool.
- The model sees profiles and aggregates, not raw rows. Sample rows (if ever offered) are capped, exclude PII columns,
  and are an explicit tool with a recorded `pii_to_model` class.
- Exports and downloads that write cell text back to a spreadsheet neutralise formula injection (prefix values that
  start with `=`, `+`, `-`, `@`).
- Ownership checks on every dataset and dashboard lookup; per-user upload and storage quotas; content-addressed paths;
  deletion with the owner/session; a tree-scan test that no code path evaluates cell content (`eval`, `exec`,
  `pd.eval`, `DataFrame.query` with user text).
- Provider data terms matter here: ask once whether the data may be processed by the configured providers.

## 9. Tests and evals **[proposal]**

**Deterministic tests**: type inference (currency strings, text dates, Excel serials, percent), header detection
(merged and offset headers), duplicate headers, hidden sheets, empty rows, the profile for each trap workbook, every
validator rule, query results versus pandas, tile id merge operations, refresh with matching and non-matching
fingerprints, golden snapshots of render models and chart SVGs (template × chart type), tree-scan for dynamic
evaluation, PII never present in a tool result, and the single-chart view: the chart rendered on its own page from
`render_model.tiles[id]` is identical (same SVG at the same fixed size) to that tile inside the dashboard, a missing
tile id or a foreign dashboard returns 404, and `?version=n` shows that version, not the latest.

**Synthetic workbooks (generated in code, with known answers):** clean sales table; header on row 4 with a title
block above; currency as text; dates as text and as serials; duplicate and ambiguous column names (`Total` vs
`Total neto`); hidden sheet; empty trailing rows; a column that is 95% null; a high-cardinality dimension (5,000
customers); outliers; a personal-data column; two files with the same schema and different values; two with
different schemas.

**Checks** (`(RunResult) -> (bool, detail)`): `number_matches(tile_id, expected, tol)`, `uses_column(name)`,
`does_not_use_column(name)`, `chart_type_is(tile_id, allowed)`, `tile_count_between(a, b)`, `no_pii_dimension`,
`asks_question` when the metric is ambiguous, `states_assumptions` (the reply says which column and aggregation it
used), `title_agrees_with_number`, and **`consistent_across_datasets`**: two different workbooks with the same schema
produce the same template, tile types, formats, colour mapping and token version (compare the render model's
*structure*, not the numbers).

Scenario wording and file names are fresh in every scenario (directive 17); never copy a customer's real file into evals.

## 10. Decisions to confirm before H1

1. Output: **decided** an interactive HTML dashboard plus a single-chart view (§5). **Open:** whether the HTML is only
   viewed in the app or also downloadable as a file, and where dashboards live and how they are shared (a human route).
2. Data engine: pandas (simple, in memory) or DuckDB (larger files, SQL generation). Row/size limits.
3. Chart library: **decided, Recharts only** (what recruitment-agent uses). **Open:** whether the model gets an image
   preview through a headless browser, or only aggregates and warnings (§5.1).
4. Locale and currency defaults; fiscal calendar; time zone for dates.
5. PII policy: which classes may reach the model, the retention period of uploaded files, who may upload.
6. Single table per dashboard (recommended for H1) or declared joins (a user-declared relationship, never model-invented).
7. Which layouts and chart types the first release supports (start with 3 layouts, 5 chart types).
