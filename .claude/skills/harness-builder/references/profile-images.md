# Profile: image generation harness **[sibling]**

What internal-comm-studio's image harness does and what to expect from one. Sources: `services/images/*`
(`spec.py`, `validator.py`, `renderer.py`, `service.py`, `canvas.py`, `text_layout.py`, `templates/*`),
`services/harness/{image_tools,image_schema}.py`, `prompts/image_design.md`, `docs/IMAGE_GENERATION_PLAN.md`,
`evals/*`, `tests/test_golden_renders.py`.

**Key fact:** in the sibling no generative image model is involved. "AI-generated images" means **the model fills a
template spec and Pillow draws it**. Generative artwork is a separate, optional, approval-gated capability (§7) that
is planned but not built.

## 1. Profile card

| Item | Image harness |
|---|---|
| Artifact | PNG at fixed formats (portrait, square, feed) plus a downscaled JPEG preview |
| Spec | `ImageSpec`: `template_id`, template fields or `blocks`, `style` (theme, headline size, alignment, text effect, fonts, per-text colour/weight/font/italic), `layout` (image position/size/fit, text position/column, veil, logo position), `background_ref` |
| Deterministic inputs | Approved assets (logo, photos, illustrations) with measured orientation, colours, busy/quiet zones, transparency; fonts with metrics |
| Validator | unknown template/field, text over limit or not fitting, unresolved placeholder, input not allowed for this workflow, font rules, ad-copy rules, glyph coverage |
| Renderer | Pillow templates registered by id; measured contrast and fit |
| Feedback signal | the model sees the preview JPEG in the tool result and the warnings list |
| Human approval | none for local renders; any publication is a separate human action |
| Evals | synthetic backgrounds with subject masks; text-over-subject share, contrast warnings, input choice, field values |
| Forbidden to the model | drawing text or logos itself, using unapproved inputs, new colours outside the brand palette, coordinates |

## 2. Spec rules

- Two template kinds: **fixed-field** templates (`vacante_clasica`, `referidos`: `headline`, `position`, `location`,
  `requirements`, `benefits`, `call_to_action`, `contact`) and **block** templates (`celebracion`, `flexible`: a list
  of `{role: headline|title|body|caption, text, rule_after, color, weight, font, italic}`; if any block changes, send
  the whole list).
- Per-workflow subset: `TEMPLATES_BY_TYPE`, `DEFAULT_TEMPLATE`, text fields and required fields per template. Keep them
  in **one registry** (metadata per template) rather than constants spread over spec, validator and tool code.
  **[audit]** (finding F-07/3.4)
- Colours are **token roles** (for example `accent`, `ink`, `surface`, `muted`) resolved to hex from the brand record
  (`AGENTS.md` 22); the model never sends hex and no palette is written in code, prompts or docs. (The sibling hard-codes
  its own four brand colours in a tokens module: do not copy them.) Positions are zones (`top|center|bottom`, `left|right|full`), never coordinates.
- Formats and sizes are constants in one place (Facebook/Meta sizes can change).
- Grouped fields `style`, `ad_copy`, `layout` merge key by key.

## 3. Validator and measurements

- Contrast: below 4.5:1 is a warning (3:1 only for text ≥ 60 px on the canvas). Phones show the canvas at about a
  third of its width: body text ≥ 36 px on a 1080 px canvas. Accent-coloured text is allowed only where the contrast check passes for the
  active brand's colours; this is a measurement, not a colour rule.
- Text-effect safety net: `text_effect: auto` adds an outline to any text that would not read and tells the model
  ("Contorno automático en…"). Contrast **warnings** only appear with `text_effect: none`, which the user must ask for.
- Fonts: only `font://<slug>` references returned by `list_available_assets`; at most 2 families per image;
  `script`/`display` only in short titles (≤ 40 characters, ≤ 2 lines); body text only sans or serif; italic only when the
  family has an italic face; a font picked by the user in this turn is **required** in the render; fonts already in the
  parent version stay valid ("grandfathered").
- Ad rules (Meta): headline and copy length limits live in `ad_rules.py` and the validator, not in the prompt.
- A background smaller than the canvas is a warning (it will be upscaled). `cover` crops the sides that do not fit; the
  prompt tells the model to keep the main subject away from the crop.
- No unresolved placeholders (`[Puesto]`), shared pattern across validators.

## 4. Inputs: assets and fonts

- Each asset: `slug`, `role` (`logo`, `photo`, `illustration`, `background`...), `title`, `description` (model-written
  at upload, labelled), `usage_notes` (user-typed, authoritative), `allowed_creation_types` (empty = every type),
  dimensions, transparency, **measured** orientation, dominant colours, `busy_zones`, `quiet_zones`.
- `list_available_assets` returns only what this workflow may use (plus chat attachments); `inspect_asset(slug)`
  returns the image itself. The prompt requires looking at the chosen image **before the first save**.
- Each image piece has at most one `background_ref`: either a **background** (fills the canvas, `cover`, needs a quiet
  zone) or an **accompanying image** (top/bottom, `contain`, for transparent illustrations or badges).
- The official logo is always drawn from the approved file; the model cannot move or restyle it beyond `logo_position`.
- A worker describes new uploads asynchronously; until then the asset says it has no description and the model is told
  to `inspect_asset` before discarding it.
- Fonts: catalogue with specimen, metrics and a model-written description; a `/typography` slash menu lets the user pin
  fonts for the turn, which the harness then requires.

## 5. Tools and loop numbers

| Tool | Notes |
|---|---|
| `list_available_assets` | assets + fonts allowed for this workflow, with measured metadata |
| `inspect_asset` | returns the image (or font specimen) as an image part |
| `read_brand_guidelines` | topic enum (`style_guide`, `design_standards`, `type_guide`, `meta_ads`); returns whole documents (token heavy; prefer short generated summaries) |
| `get_current_image` | spec, warnings, version, preview of the viewed (or latest) version |
| `save_social_image` | `{spec, change_summary, start_new?}`; schema specialised per workflow |

`MAX_TOOL_STEPS = 7` for text workflows, `10` for image workflows; `MAX_RENDERS_PER_TURN = 3`; history 24 messages;
preview 768 px JPEG; `change_summary` ≤ 300 characters.

## 6. Prompt content (image design guide)

`prompts/image_design.md` is **one shared guide** for every image workflow. It teaches the order of work, not
examples: pick the image (background vs accompanying; read descriptions, `usage_notes`, zones) → look at it → place
text in quiet zones, away from the subject → choose text colour by what is **behind** the text → lightest legibility
aid that works (`text_effect`, then `text_veil`) → mind the crop → text hierarchy (one dominant block, group related
data, fewer blocks) → review each version (at most two self-corrections, one line about what changed) → user requests
beat the guide → list of what each field controls → real limits (brand colours only, library fonts only, zones not
coordinates, official logo always present, authorised images only, no new illustrations).

## 7. Generative artwork (planned, not built) **[sibling plan]**

`generate_artwork` is offered only when enabled in settings; the model cannot approve. Lifecycle
`pending → approved | rejected`; a pending artwork may be previewed inside a template with a "pending approval" mark
but cannot be downloaded; approving creates a new clean version. Server-side style wrapper (palette, flat or
photographic background, empty space for text, no letters, no logos, no realistic people). Caps (proposed): 5 per chat
and 20 per user per day, counted from rows, failed attempts included. Stored apart from chat attachments so it can
never become a usable e-mail/input asset before approval. Character/mascot images need reference sets and a scope
decision first.

## 8. Tests and evals for this profile

- `test_image_validator`, `test_image_renderer`, `test_image_layout`, `test_image_harness`, `test_image_storage`,
  `test_golden_renders` (4 templates × 3 themes × 3 sizes), `test_font_*`, `test_tool_trace`, `test_image_evals`.
- Evals: `cumple_sujeto_derecha/izquierda`, `cumple_oscuro_centro`, `cumple_fondo_saturado`, `cumple_sticker`,
  `cumple_foto_chica`, `cumple_sin_fondo`... each pairs a request with fresh wording and a synthetic background whose
  mask lets `text_clear_of_subject(max_share=0.08)` measure whether text covers the subject. Also scenarios where the
  chat starts untyped (the model must set the type, or ask) and where data is missing (the model must ask, not invent;
  `no_image` + `asks_question`).
