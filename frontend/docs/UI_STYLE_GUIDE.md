# UI Style Guide

Read this before building or changing any UI. The shared components in `src/components/common/` are the source of truth
for shape, size and colour: use them instead of hand-writing their markup. When a component is missing a variant you
need, add it to the component (and to this guide), never a one-off copy in a page.

This is a **white-label** product: the same code is shown under different brands. The guide follows the structure and
the conventions of recruitment-agent's admin style guide (semantic roles with three tones, opacity tints, structural
variables, compact density, shared pills and form controls) and replaces its one brand-specific thing, the corporate
colour, with a **brand record**. No brand name, colour value, logo, font or legal text is written in code, styles, copy
or this guide (`AGENTS.md` 22).

Status: this guide is written **before** the frontend exists. Components and guard tests listed here are the contract to
build; the table in §13 says which exist. Update it in the same change that adds one.

Some rules are enforced by tests: `src/style.guard.test.js` (pills), `src/formControls.guard.test.js` (raw form
controls), `src/security.guard.test.js` (`alert()` / `confirm()`, unsafe HTML, token-like `localStorage` keys),
`src/brand.guard.test.js` (§1.5) and `src/icon.guard.test.js` (§8). Never loosen a guard to make it pass.

## 1. Colors

### 1.1 Semantic roles with three tones

Every colour in the UI is a **role** that resolves to a value from the active brand record. Components, charts and
styles use roles only.

| Role | Tones | Used for |
|---|---|---|
| `primary` | `light`, default, `dark`, plus `primary-contrast` (text on a solid primary) | main actions, focus rings, active navigation, selected state, the series a chart is about |
| `success` `warning` `danger` `info` | `light`, default, `dark` | `Badge`, `StatusPill`, banners, validation, `Button` variants, deltas |
| `neutral` | `light`, `muted`, default, `dark` | secondary labels, disabled and inactive states |
| `accent` (optional) | default | a second highlight when the brand defines one |
| Structure | `--bg-body`, `--bg-sidebar`, `--bg-header`, `--bg-card`, `--bg-subtle`, `--bg-input`, `--bg-hover`, `--border-main`, `--border-subtle`, `--text-primary`, `--text-secondary`, `--text-muted` | surfaces, borders, text |
| Data | `--chart-1` … `--chart-8` (ordered series), `--chart-grid`, `--chart-axis` | charts only (§11.3) |

- **Semantic layer first:** use the role classes (`primary`, `neutral`, `success`, `warning`, `danger`, `info`) and the
  structural classes (`bg-card`, `bg-subtle`, `border-main`, `text-secondary`, ...). They adapt to light and dark on
  their own.
- **Role variables hold RGB triplets** (`--color-primary-rgb`, `--color-primary-light-rgb`, ...), and the Tailwind
  config maps each tone with a `withOpacity(variableName)` helper, so opacity utilities work (`bg-primary/20`).
- **No palette utilities.** Tailwind scale classes such as `bg-amber-500` or `text-slate-600` are not used in application
  code: their hues do not follow the brand record. (recruitment-agent allows five scales; here none, because status and
  neutral values also come from the record.) The utilities left are the roles, the structural classes, `white`, `black`
  and `transparent`.
- **No literal colours** (`#hex`, `rgb()`, `hsl()`, named colours) in components, styles, charts or inline `style` props.
  They exist only in the tokens module, the brand editor and tests.
- A colour never carries meaning alone: pair it with an icon, text or a pattern (§11.6).

### 1.2 Tint recipes (use these, do not invent others)

| Pattern | Classes |
|---|---|
| Soft fill (`Badge`, chips, tiles) | `bg-{role}/20 text-{role} border border-{role}/30` |
| Solid action | `bg-primary hover:bg-primary-dark text-primary-contrast` (and `bg-danger hover:bg-danger-dark` for `danger-solid`) |
| Subtle destructive action | `bg-danger/10 text-danger border border-danger/20 hover:bg-danger/20` |
| Neutral surface action | `bg-subtle hover:bg-hover border border-main text-secondary` |
| Focus | a `primary` ring or border; errors use `danger` |

Because every recipe puts a role colour on a tint of itself, **a brand's colours must pass contrast on the composite**,
not only on a plain surface (§1.4).

### 1.3 Dark and light

`darkMode: 'class'`: the root element carries `dark`, and every role and structural variable has a value in both modes.
The brand record stores both (or the explicit light values plus a documented derivation for dark); the theme provider
writes `:root` and `html.dark`. A role missing in either mode is an error, not a fallback.

### 1.4 The brand record

| A brand record sets | A brand record never changes |
|---|---|
| Product name (shown through interpolation, never hard-coded), logo, favicon, domain | Component shape: corners, spacing, sizes, density (§2, §3) |
| A value for every role in §1.1, in light and dark (the editor may **pre-fill** a suggested set, which is saved as data) | Which role means what (`danger` is always the error or destructive role) |
| Heading and body font families and their files | Layout, navigation structure, interaction patterns |
| Locale, language, time zone, number and currency formats | Accessibility minimums (§12) |
| Legal footer text | Security rules (`AGENTS.md` 11-13) |

A missing brand record, or a record missing a role or a mode, is an **explicit error** that names the missing field.
There is no default brand in code (`AGENTS.md` 16, 22). Development and tests use a seeded **test brand row** (data, with a
neutral invented name), never a code constant.

Saving a record is refused, with a message naming the failing pair, unless:
- text on its background reaches **4.5:1** in both modes: `--text-*` on `--bg-*`, `primary-contrast` on `primary`, and for
  each status role the soft-fill composite (`{role}` text on `{role}/20` over `--bg-card`);
- `--chart-1` … `--chart-8` reach **3:1** against `--bg-card` and are distinguishable from their neighbours;
- the `light`/`dark` tones keep their order (`dark` is darker than the default, `light` lighter) so hover states stay visible;
- logo and font files pass the upload rules (type by content, size caps).

The contrast and distance functions are shared by this validator, the theme provider and the chart tests.

### 1.5 The brand guard test

`src/brand.guard.test.js` scans every non-test file under `src/` outside `styles/tokens.*` and the brand editor, and fails
with `file:line` and the fix when it finds: a hex, `rgb()` or `hsl()` literal; a Tailwind palette scale class; a
`style={{ color: ... }}` literal; or a product name from a test-only denylist (the test brand's name and common
placeholders). Allowlist entries need a `// TODO(brand)` reason.

## 2. Typography and density

- Two families, both from the brand record and exposed as variables and Tailwind families: `font-sans` (body, UI) and
  `font-heading` (titles, KPI figures). A stack ends in a generic family (`sans-serif`) as the last technical fallback; it
  is never a named brand font.
- The interface is **compact**. Reference sizes:

| Element | Size and weight |
|---|---|
| `Button` | `text-xs font-semibold`, `px-3 py-1.5`, icon `w-3.5 h-3.5` |
| `Badge` | `sm`: `text-[10px] px-2 py-0.5`; `md`: `text-xs px-2.5 py-1`; icon `w-3 h-3` |
| Form controls | `text-sm` (`lg`) or `text-xs`/`text-sm` by size (§9), `rounded-lg` |
| Table cells and body text | `text-xs` / `text-sm` |
| Section titles | `font-heading`, `text-lg`–`text-2xl` |
| Navigation icons | `w-4 h-4`–`w-5 h-5` |

- Text smaller than 10 px is never used; 10 px is only for badges and counters that also carry an icon or a colour role.
  Text people must read to do their task is at least 12 px.
- Numbers in tables and KPIs use tabular figures (`tabular-nums`) so columns align.

## 3. Corners

| Element | Radius |
|---|---|
| Pills / badges (`Badge`), status pills (`StatusPill`), small chips, toasts, floating indicators | `rounded-md` / `rounded` |
| Buttons (`Button`), inputs, cards, panels, dashboard tiles | `rounded-lg` |
| Modals, large containers | `rounded-xl` / `rounded-2xl` |
| Avatars, status dots, notification dots (`AlertDot`), spinners, toggles | `rounded-full` |

`rounded-full` is only for things that are round (dots, avatars, toggles). A label with text is never `rounded-full`.

## 4. Pills: `Badge` and `StatusPill`

- **`Badge`** (`components/common/Badge.jsx`) is every small label: dataset state, counts, tags, connection state,
  warnings on a tile.
  - `color`: `success | warning | danger | info | primary | neutral` only (no colour names).
  - `size`: `sm` (default, 10 px text) or `md` (12 px text).
  - `icon`: an icon name (`"calendar"`) or a node (a spinner, a status dot).
  - `className` only for layout and behaviour (`animate-pulse`, `cursor-help`, `self-start`, `w-fit`, `font-mono`),
    never to restyle colour, padding, radius or weight.
- **`StatusPill`** (`components/common/StatusPill.jsx`) is the one status of a table row (icon tile + label), such as a
  dataset's `queued | parsing | ready | failed | needs_review`.
- **`AlertDot`** (`components/common/AlertDot.jsx`) is the notification dot: solid `danger`, never animated, no tooltip.
  With `count` it is a round counter placed inline after a title or tab label; without it, a plain dot; `corner` pins it to
  the top-right corner of an avatar (the avatar needs `relative`). Always pass `label` (read by screen readers). With
  `onClick` it renders as a `<button>`, its `label` says what the click does, and it sits next to other buttons or links,
  never inside one.
- Plain values (dates, roles, numbers in a table) stay as text, not pills.
- Never hand-build a pill (`rounded-full` + `border` + small text in a `className`): `src/style.guard.test.js` fails.

## 5. Buttons

Use `components/common/Button.jsx` (`variant`: `primary | secondary | subtle | ghost | danger | danger-solid`; `icon`;
`isLoading`, `loadingText`; `as` for a link). An icon-only action is a `Button` with `icon` and a `Tooltip`. One `primary`
button per view area. Disabled buttons use `disabled:opacity-50`; a loading button is also disabled.

### Loading states

While content whose shape is known loads (cards, tiles, tables), show `Skeleton` blocks (`components/common/Skeleton.jsx`)
laid out like that content, wrapped in one `SkeletonGroup` whose accessible label comes from the translation catalogue.
`className` on `Skeleton` sets only size and layout. Keep `Spinner` for actions in progress (a `Button` with `isLoading`)
and for content whose shape is unknown.

## 6. Tooltips

- Use `components/common/Tooltip.jsx` (and `InfoTooltip` for ⓘ help icons). Never hand-build tooltip markup, and use
  `title=` only for a one-word action hint or "full text on truncation".
- Describe content with props, not JSX: `content="..."` (short label), or `title` / `icon` / `tone` / `body` /
  `rows=[{label, value}]` / `footer`. `tone` is semantic (`neutral | muted | primary | success | warning | danger | info`).
  Pass a JSX node as `content` only when no prop combination fits.
- Use `fill` when the trigger sits in a grid cell or row and must keep stretching; use `isOpen` + `tone="danger"` for
  persistent field-validation errors.
- Chart tooltips reuse this look, built from tokens (§11.5).

## 7. Feedback

All user feedback goes through `toast` from `sonner` (`toast.success()`, `toast.error()`, `toast.warning()`) and the
`<Toaster />` keeps `closeButton`. Confirmations use the `useDialog().confirm()` modal. Never native `alert()` /
`confirm()` (`AGENTS.md` 7).

A condition that stays until someone fixes it (a data source disconnected, a brand record missing a role) is a
**`TopAlertBanner`** (`components/common/TopAlertBanner.jsx`) at the top of the main area: an icon, the text and a link to
the screen that fixes it. Several stack. Never hand-build one.

## 8. Icons

**Lucide is the only icon source, and every icon is searched there first.** (`lucide-react`, wrapped by
`components/common/Icon.jsx`.)

1. **Before using any icon, search Lucide for it**: by the concept and its synonyms in the Lucide catalogue
   (`lucide.dev/icons`, which searches names and tags) or in the installed package (list its exports and filter by
   keyword). Do this even when you think you know the name: Lucide renames icons between releases and often has a better
   one than the first guess.
2. **Confirm the exact name exists in the installed `lucide-react` version** (the `Icon` wrapper resolves a kebab-case
   name such as `layout-dashboard` to the component).
3. If the concept recurs, add it to the table below so the same concept always looks the same in navigation, cards, tables,
   tabs and tooltips.
4. **Only if no Lucide icon fits after searching**, stop and ask the user before drawing anything. An approved custom icon
   lives in `components/common/CustomIcons.jsx` with a line in the table that lists the Lucide searches that were tried.
5. Never use emoji as icons, another icon library, an inline `<svg>` in a page, or an image file for an icon.
   **Brand marks (logos) are not icons**: they come from the brand record through one `BrandLogo` component, with `alt`
   built from the product name.

`src/icon.guard.test.js` fails when a literal `name` passed to `Icon` does not exist in the installed `lucide-react`, and
when `<svg` appears outside `Icon.jsx`, `CustomIcons.jsx`, chart components and `BrandLogo`.

| Topic / concept | Lucide icon (confirm in the installed version) |
|---|---|
| Dashboard / home | `layout-dashboard` |
| Datasets / uploaded files | `file-spreadsheet` |
| Upload | `upload` |
| Download / export | `download` |
| Column chart / bar chart | `chart-column` (older releases: `bar-chart-3`) |
| Line chart | `chart-line` |
| Pie chart | `chart-pie` |
| Table tile | `table-2` |
| KPI tile | `gauge` |
| Reports | `file-text` |
| Schedules | `calendar-clock` |
| Share | `share-2` |
| Filters | `sliders-horizontal` |
| Refresh / re-run | `refresh-cw` |
| Data quality / warnings in data | `triangle-alert` |
| Verified / healthy | `shield-check` |
| Users / team | `users` |
| Single user / account | `user` |
| Settings | `settings-2` |
| Appearance / brand | `palette` |
| Edit | `pencil` |
| Delete | `trash-2` |
| Search | `search` |
| Mail | `mail` |
| Open in its own page | `external-link` |

## 9. Form controls

Every field in a form, a settings view or a modal is a shared component from `components/common/`. They share one look:
`rounded-lg`, `bg-input`, `border-main`, a `primary` border on focus and a `danger` border on error
(`formControlStyles.js`). `src/formControls.guard.test.js` fails on a raw `<select>` or `type="checkbox"` outside
`components/common/`, and on a raw text `<input>` / `<textarea>` outside its short allowlist.

| Need | Component |
|---|---|
| Text, number, email, password, date, time | `TextInput` |
| Multi-line text | `Textarea` |
| Short fixed list (native dropdown) | `Select` |
| Label, ⓘ help, hint or error message around a field | `FormField` |
| Yes/no | `Checkbox` (inside a `<label>` with its text) |
| Long or server-searched list, one value | `SearchableSelect` |
| Server-searched list, many values shown as removable tags (forms) | `SearchableMultiSelect` |
| Filters inside a `FiltersMenu` popover | `FilterSelect`, `FilterMultiSelect`, `FilterDateRange`, `FilterCheckbox` |
| Date range in a toolbar | `DateRangePicker` |
| Toolbar search with the filters toggle | `SearchBar` |
| File choice for uploads | `FileDropzone` (§10) |
| A colour role in the brand editor | `ColorField` (value input + swatch + live contrast result; the only place a colour value is typed) |

- **`TextInput`**, **`Select`**, **`Textarea`** take the native props plus:
  - `size`: `sm` (`py-1.5`, toolbars, compact editors, dense modals), `md` (`py-2`, default for forms) or `lg` (`py-2`
    with `text-sm`, settings rows).
  - `error`: danger border (pass the message to `FormField` to show it). `modified`: primary border and tint for an
    edited, unsaved value.
  - `className`: layout and type only (`w-24`, `text-right`, `font-mono`, `font-bold`). A width, text size, background or
    padding given here replaces the default one, so never restyle the border, radius or focus.
  - `TextInput` only: `icon` (leading icon name), `addon` (attached leading segment), `suffix` (muted unit inside the
    field), `trailing` (a node on the right, such as a show-password button), `wrapperClassName`.
- **`FormField`**: `label`, `required` (adds ` *`), `htmlFor`, `info` (string, or `{ title, body }` for the ⓘ
  `InfoTooltip`), `labelAside` (a node at the right of the label row), `hint` (muted text below) and `error` (danger
  message below, replaces `hint`). A label with richer content can stay custom.
- Do not hand-build a dropdown, checkbox or text field in a page, and do not copy a component to restyle it: add the
  variant to the component and to this section.

### Multi-selects: which one

`SearchableMultiSelect` (forms): options come from the server as you type (`fetchOptions`, `fetchOptionsByIds` for the
saved values), the choice shows as removable tags, and some values can be locked (`unremovableValues`). `FilterMultiSelect`
(filters): the caller passes every option up front, the choice is a checkbox list in a small popover with a one-line
summary. They stay separate: merging them would put server paging, tags and locked values into a filter, or a local
checkbox list into a form picker, without removing code from either.

## 10. Uploads

- **`FileDropzone`** (`components/common/FileDropzone.jsx`) is a labelled button plus a drop target. It checks extension and
  size **only for UX** against the limits the server returns (`GET /api/datasets/limits`); nothing is hard-coded.
- One row per file: name, size, a `StatusPill`, a `role="progressbar"` bar from `progress_pct`, the stage name, **Cancel**
  while running, **Retry** after `failed`, **Delete** after a terminal state (dialog confirm). Results are toasts.
- A dataset's warnings (`leading_zeros_lost`, `cast_failures`, ...) show as a collapsible list and as a `warning` `Badge`
  with a count on every tile that uses an affected column.
- The review step for ambiguous files is a modal dialog with the questions grouped and real examples from the file. See the
  `sheets-upload` skill for the behaviour.

## 11. Dashboards and charts

Charts are drawn with **Recharts only** (`AGENTS.md` 10), through a **chart registry**: one component per chart type,
each reading data from the dashboard's render model and styles from the tokens. A new chart type is a registry entry, a
snapshot test and a row in this section, never a one-off in a page.

### 11.1 Layout

- A dashboard is a grid of **tiles** on a named layout template (for example a row of KPI tiles above two chart columns).
  Tiles never use absolute positions or free coordinates. The grid collapses to one column under the small breakpoint.
- Every tile has the same chrome: title (and optional subtitle or units), an `InfoTooltip` for definition and filters, a
  menu (`Button` `ghost` with icon), an **Open in its own page** link (`external-link`) and, when its data has warnings, a
  `warning` `Badge`.
- The single-chart page (`/dashboards/:dashboardId/charts/:tileId`) renders the **same tile component** from the same
  render-model slice, larger, with the same tokens and formats. It is not a second implementation.
- Page order: title and filters first, KPIs next, charts after, detail tables last.

### 11.2 Chart choice

Choose by the question and the data shape; the spec's enums enforce limits and the UI never exceeds them.
- Change over time → line (or area for volume). Comparison between categories → bars, sorted descending unless the
  category order is meaningful. Share of a whole → pie or donut **only** for a few parts, otherwise bars. Relationship of
  two measures → scatter. One headline number → KPI tile with a comparison and a trend.
- Bars start at zero. No dual axes. No 3D. No more than the validator's category limit; the rest is "Other" or `top_n`.
- Limits (categories per chart, series per line, rows per table) are settings read from the server, not UI constants.

### 11.3 Colour in charts

- Series colours are `--chart-1` … `--chart-8` **in order**; the registry assigns colours by category value so the **same
  category has the same colour in every tile** of a dashboard.
- Grid and axis lines use `--chart-grid` and `--chart-axis`; positive and negative deltas use `success` and `danger`,
  always with an arrow or sign as well.
- One highlighted series on muted context beats eight saturated ones: use `primary` for the series the question is about
  and `--text-muted` for the rest.
- Never a literal colour in a chart. Charts re-read the variables when the theme or brand changes.

### 11.4 Numbers, dates and text

- **Every number is formatted by shared helpers** (`formatNumber`, `formatCurrency`, `formatPercent`, `formatDate`,
  `formatDuration`) that read locale, currency and time zone from the brand record. No `toFixed` or `toLocaleString` in a
  component (`AGENTS.md` 17).
- Large values use compact notation on axes (`1.2 M`) and full values in tooltips. Units are in the title or axis label.
- Labels are truncated with an ellipsis and the full text in a `Tooltip`; text never goes below the minimums in §2.
- The UI never invents numbers (`AGENTS.md` 19): it shows what the render model contains.

### 11.5 Interaction

- Hover and focus tooltips show the value, its label and, when useful, the share of the total, with the `Tooltip` look and
  tokens.
- Legends are interactive when there is more than one series (toggle visibility) and omitted when direct labels are
  clearer (up to five series).
- Filters live in a `FiltersMenu`; applying one updates every tile and shows the active filters in the dashboard header.
- Animations are short and respect `prefers-reduced-motion`.

### 11.6 States and accessibility of a tile

- **Loading:** `Skeleton` with the tile's shape. **Empty:** a muted message and the reason ("no rows after these filters").
  **Error:** `danger` text, the message from the server, a retry `Button`. **Partial data:** the `warning` `Badge`.
- Each chart has an `aria-label` that states what it shows, and a **table alternative** (the same data in a visually
  hidden or toggled table). Colour is never the only channel: add direct labels, patterns or markers.
- Graphical elements (bars, lines, markers) reach 3:1 contrast; text reaches 4.5:1.
- Tiles and their menus are keyboard-operable; focus is visible (a `primary` ring).

## 12. Language, text and accessibility

- **No hard-coded user-facing text.** Every string comes from the translation catalogue; the language comes from the brand
  record's locale. The product name appears only through interpolation (`{productName}`).
- **Accessibility minimums** (brand-independent): text 4.5:1 and large text or graphics 3:1 contrast; pointer targets at
  least 24 × 24 CSS px (WCAG 2.2 AA) and preferably 28 px or more; visible focus; a label on every control;
  `aria-live="polite"` for status changes; no information by colour alone; `prefers-reduced-motion` honoured.
- Dark and light modes are both complete; every role has a value in each.

## 13. Component and guard status

Update this table in the same change that builds one. Nothing below exists yet.

| Item | Status |
|---|---|
| `Button`, `Badge`, `StatusPill`, `AlertDot`, `Tooltip`, `InfoTooltip`, `Icon`, `TopAlertBanner`, `Skeleton`, `SkeletonGroup`, `Spinner` | to build |
| Form controls (§9) | to build |
| `FileDropzone`, upload row, review dialog (§10) | to build |
| Tailwind config (`withOpacity`, role and structural mappings), tokens module, theme provider, `BrandLogo`, `ColorField`, brand editor with validation (§1) | to build |
| Chart registry, tile chrome, single-chart page, format helpers (§11) | to build |
| `style.guard`, `formControls.guard`, `security.guard`, `brand.guard`, `icon.guard` tests | to build |
