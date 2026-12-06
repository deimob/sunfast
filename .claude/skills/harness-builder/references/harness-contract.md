# The harness contract

What to expect from any harness, whatever it produces. Sources: `internal-comm-studio/AGENTS.md`, its audit
(`backend/docs/2026-12-01-ai-harness-architecture-audit.md`), `services/harness/*`, `services/images/*`,
`services/llm/*`, `IMAGE_GENERATION_PLAN.md`. Tags: **[sibling]** implemented, **[audit]** recommended there but not
built, **[proposal]** mine.

Section map: §1-6 H1 skeleton, §7-8 H2 feedback, §9-10 H3 grounded inputs, §11-13 H5 workflows and governance.
Testing is in `testing-and-evals.md`.

## 1. Layers

```
api/            thin routes: authorize, load ids, hand off to the harness; SSE for the chat
services/
  harness/      agent_loop, state, tools registry + one module per toolset, prompt_loader, session_naming
  <artifact>/   spec.py, validator.py, renderer.py, service.py (create_*_draft), templates/
  llm/          facade (generate, stream), types, tasks, capabilities, adapters/<provider>.py
prompts/        base policy, router, per-workflow guides, shared design guides   (markdown, in git)
evals/          scenarios, checks, synthetic inputs, runner   (outside src/)
```

- **Routes never contain harness logic**; the harness never imports routes.
- **Domain services know nothing about the model.** `create_image_draft` validates, renders and stores; it works the
  same from a tool, an HTTP route or a script. That is what makes it testable without an LLM.
- **One registry per concept** (tools by workflow, templates by id, tasks by enum). Everything else derives from it.
  Adding a workflow must not require editing the loop, the generic tool dispatcher or the routes. **[audit]** (the
  sibling still has `if creation_type == ...` branches in generic code, finding F-07; do not copy them)
- **Modular monolith.** API + one worker + database + cache + filesystem is enough. No agent framework, vector
  database, MCP server or microservices unless a concrete consumer exists. **[sibling audit verdict]**

## 2. The spec

- A Pydantic model with `model_config = ConfigDict(extra="forbid")`, `Literal`/enum fields, `max_length` on strings,
  bounded list sizes (`MAX_BLOCKS`, `MAX_REQUIREMENTS`). Unknown field → validation error naming it. **[sibling]**
- The tool's JSON Schema is **generated from the same types** (`get_args(Literal[...])`), specialised per workflow
  (only the templates, fields and formats that workflow may use). Never maintain a second, hand-written copy. **[sibling]**
  for enums, **[audit]** for generating the whole schema from the Pydantic model.
- Validate tool arguments with the Pydantic model **before** the handler runs, and reuse the same model in HTTP routes
  for the same operation. **[audit]** (finding F-08: the sibling validates only some tools)
- Gemini accepts an OpenAPI-style subset of JSON Schema: keep a converter and an SDK acceptance test.
- A spec is data, never code: no expressions, no `eval`, no free-form HTML/SVG/formulas.
- The spec stores **references**, not copies (`asset://slug`, `font://slug`, column names), resolved against an
  allowlist at validation time.

## 3. The validator

Pure function `validate(raw_spec, allowed_inputs, ...) -> Checked(spec, errors, warnings, resolved_inputs)`.

| Kind | Meaning | Reaches the model as |
|---|---|---|
| **Error** | The artifact cannot be produced or breaks an invariant (unknown field/template, text over its limit, unresolved placeholder like `[Puesto]`, input not allowed, font rules) | Tool result with `is_error=True` and `{"ok": false, "errors": [...], "hint": "..."}` |
| **Warning** | A measured quality issue the model may judge (contrast below 4.5:1, upscaled background, truncated label) | Success result with a preview and a `note` saying what to do next |

- Error messages are written for the model **and** the person: say what to change and list the valid options
  ("usa una de estas plantillas: a, b, c"). Same language as the UI.
- Never silently fix a spec. If a default is applied (e.g. no template given), say so as a warning with the
  alternatives. **[sibling]**
- Deterministic rules live here, not in the prompt: sizes, limits, contrast math, allowed inputs, placeholders,
  required fields per template.
- An allowlist beats a blocklist. If the model's output can contain markup, allow known tags/attributes and reject the
  rest; better, do not let the model write markup. **[audit]**

## 4. Renderer and storage

- **Deterministic**: same spec + same inputs → same bytes (within a small tolerance for antialiasing). Templates are
  code registered by id (`templates/__init__.py`), each with its own text-fit and layout rules.
- **Brand/design tokens in one module** (palette, typography, spacing, legal text) read by renderers and injected into
  prompts. Do not hand-copy values into prompts, docs and templates. **[audit]** (finding F-15)
- The renderer reports `warnings` from **measurement** (contrast, fit, overlap), not from the model.
- **Immutable versions**: table with `session_id`, `version` (unique together), `spec` (JSON), `storage_path`,
  `width_px`/`height_px` (or equivalent), `validation_report` (`warnings`, `inputs_used`), `change_summary`
  (trimmed to 300), `created_by` (`ai` | `manual`). Files get a random name under a per-session folder resolved with a
  safe-path helper; delete files with the session. **[sibling]**
- Write the file **after** validation and render succeed; remove it if the database insert fails (no orphan files).
- Record exactly which inputs were used (slugs, and ideally content hashes). **[audit]** (sibling assets are mutable,
  finding F-12)
- A version can be regenerated from its stored spec at any time; keep a test for that (golden renders).

## 5. Tools

- **A tool = name + description (for the model) + JSON Schema + handler** `(state, args) -> ToolResult`. Descriptions
  state limits and when to call ("Máximo 3 versiones por turno", "Llámala antes de cambiar una imagen existente").
- **Result helper** `json_result(name, payload, is_error=False, image=None, image_mime_type=None)`; the dispatcher
  stamps `tool_call_id`. Payloads are JSON; images ride in the result as bytes. **[sibling]**
- **Minimum toolset per artifact:** `get_current_<artifact>` (what the user is viewing or the latest, with spec,
  warnings and a preview) and `save_<artifact>` (spec + `change_summary` + optional `start_new`). Add `list_*` and
  `inspect_*` for inputs (H3).
- **Toolsets by workflow**, chosen by a function of the session state; an untyped session only gets the one tool that
  chooses the type. An unknown tool name returns an error result, never an exception. **[sibling]**
- **Side-effect classes** (write them in the tool's metadata): `read`, `creates_version`, `creates_pending_record`.
  There is **no** `sends`, `approves`, `deletes`, `changes_settings` class available to the model. **[sibling]**
- **Exceptions inside a handler become a tool error**, not a crashed turn: the earlier commits of the turn are already
  durable and the user would be left without a reply. **[audit]** (finding F-19)
- **Trace**: for each call record `{name, label, ok, detail}` where `detail` is only a *reference* the call acted on
  (an asset slug, a guide topic, a type id), never free text the model wrote or personal data. **[sibling]**
- **Idempotency**: drafts may create a row per call; anything that creates a pending real-world action needs an
  idempotency key (turn + artifact + scope). **[audit]**
- Per-tool timeout and metadata (`side_effect`, `pii_to_model`, `timeout_s`). **[audit]**

## 6. LLM layer, prompts and the agent loop

**LLM layer** **[sibling]**
- Facade `generate(req)` / `stream(req)`; types `LLMRequest(task, model, system, messages, provider, tools, creativity,
  reasoning, max_output_tokens)`, `LLMResponse(text, tool_calls, input_tokens, output_tokens, stop_reason,
  raw_provider_parts)`, `ToolSpec`, `ToolCall`, `ToolResult(image_bytes, image_mime_type, is_error)`, `ImagePart`.
- Business code passes **intent** (`task`, `creativity`, `reasoning`, tools), never SDK parameters (`temperature`,
  `effort`, `tool_choice`). `TASK_DEFAULTS[LLMTask]` holds creativity, reasoning and `max_output_tokens` per task.
- SDKs (`google.genai`, `anthropic`) are imported **only** inside `adapters/`; a test scans the tree to enforce it.
- Adapter quirks stay in adapters: Gemini pins `api_version="v1beta"` and round-trips provider parts
  (`raw_provider_parts`, thought signatures) across tool turns; Claude never gets sampling parameters or forced
  `tool_choice`; Claude accepts images only inside **successful** tool results.
- The provider is named by what it is in code and UI (`claude`, not the vendor's SDK name). Default provider and
  model come from settings stored in the database; the model id is data, not a code constant.
- Errors: `LLMError` hierarchy (`Configuration`, `Auth`, `RateLimit`, `Overload`, `Refusal`, `Truncated`). Retry only
  rate-limit/overload, with bounded delays. **Map provider "max tokens" to `Truncated`**, set explicit timeouts, offer
  `generate_structured(req, schema)` for non-tool outputs (router, audience rules), reuse clients, cache the stable
  prefix where the provider supports it. **[audit]** (finding F-10)
- Image *generation* is a separate capability (own task, own model setting, approval lifecycle), never folded into
  text `generate`. **[audit]**

**Prompts** **[sibling]**
- Markdown files in git: `harness_system.md` (global policy), `router.md` (type choice), `types/<workflow>.md`
  (audience, tone, required facts), shared guides (`image_design.md`). A loader concatenates base + workflow (+ shared
  guide) + a **runtime block** (today's date in the business timezone, active type, user name, defaults).
- Principles, not test cases (directive 17). No names, phrases, colours or values from a test chat or screenshot.
- Rules that must always hold are **also** validators or tool constraints; the prompt explains them so the model
  succeeds on the first try.
- Prompt text says what the *harness* will do ("el sistema agrega contorno… es una red de seguridad"), so the model
  does not duplicate or fight deterministic behaviour.
- Never name test scenarios, internal ticket ids or file paths in prompts.
- Record a hash per fragment per call. **[audit]**

**Agent loop** (`run_harness_turn`) **[sibling]**
1. Resolve provider/model: session override → settings. Fail with a named error when none is configured; no fallback
   chain.
2. Build messages: last N persisted **text** messages (default 24; tool calls and results of earlier turns are not
   replayed) + the new user message with attachment notes and image parts. Append short state notes the model needs
   ("the user is viewing version 3").
3. Persist the user message and commit **before** calling the model.
4. Loop up to `max_steps` (per workflow; larger for artifact types: reading inputs + up to 3 renders + the reply):
   call the model → if tool calls: append the assistant message with `raw_provider_parts`, run each call, append a
   `tool` message with the results, continue; else take the text and stop. When the type was just chosen, rebuild the
   system prompt, tools and step budget and continue in the same turn.
5. Hitting the step limit yields a fixed, user-readable message telling the person to review the current version.
6. Stream events: `text_delta`, `text_reset` (when a streamed step turned out to have tool calls), `tool_start`,
   `tool_result`, `session_meta`, `<artifact>_updated`, `done`, `error`. Tool labels are human-readable.
7. Persist the assistant message with `tool_trace`, artifact ids, `model_used`, token usage; update
   `last_message_at`; commit.
8. Errors: `LLMError` → `error` event with its message; any other exception → generic message and log only the type
   name. Always finalise side tasks (session title) in `finally`.
- **The turn owns its DB session** (`SessionLocal()` inside the generator, rows reloaded by id). **[audit]** (F-01)
- The loop accepts injected `llm_generate_fn` / `llm_stream_fn` / `title_generate_fn` so tests and evals run the real
  loop with a scripted or real model. **[sibling]**
- Session titles come from a cheap background task with a deterministic fallback from the first message.

## 7. Feedback: the model sees its work

1. `save_*` validates, renders, stores a version and returns the **preview** (downscaled JPEG, ~768 px) as the tool
   result image plus `{ok, <artifact>_id, version, spec, warnings, renders_left, note}`.
2. **Warnings are not errors.** A render with warnings is a success so the preview image can be delivered.
3. **Cap**: at most `MAX_RENDERS_PER_TURN` (3 = first version + 2 corrections). Only successful renders count; the
   cap message tells the model to answer with what exists and wait for feedback.
4. **`note`** says what to do next, computed in code (e.g. escalate contrast warnings when renders remain; when none
   remain, tell the model to report the issue to the user).
5. The prompt tells the model to correct itself at most twice and to say in one line what it changed.
6. `get_current_*` returns the preview too, so the model knows what exists; chat history keeps only message text.

## 8. Edits

- **Partial merge** `merge_spec(base, changes)`: a key in `changes` replaces; `None` or `""` removes the field so its
  default applies; grouped fields (`style`, `layout`, `ad_copy`) merge **key by key at every depth**; lists replace as a
  whole (say so in the prompt: "si cambias cualquier bloque, manda la lista completa").
- **Base version**: this turn's last render → the version the user is viewing (`viewed_image_id`, sent by the UI) →
  the latest. Tell the model which version the user is looking at.
- `start_new=true` starts from an empty spec.
- Explicit user requests beat the guide; the model may suggest an alternative in one line but never refuses what a field
  allows. Never say "the design is fixed" when a field permits the change.
- Cross-version rules: keep what the user asked for or approved; adjust the rest only if it improves the result and say
  so. A font/asset already in the parent version stays valid after its rule changes ("grandfathered").

## 9. Grounded inputs (assets, datasets, fonts)

- A `list_available_*` tool returns the **only** inputs the model may reference, filtered by the session's workflow
  (an input's `allowed_creation_types`; empty means every type) plus this chat's attachments. The validator re-checks
  the allowlist, so a hallucinated reference fails even if the model skips the tool.
- `inspect_*` returns the input itself (an image part, a data profile) for the model to look at.
- **Measure in code, describe with the model:** orientation, dominant colours, busy/quiet zones, transparency, sizes,
  column types and ranges are computed deterministically at upload; a model-written description is stored next to
  them and labelled as such. User-typed `usage_notes` are authoritative preferences and are shown verbatim.
- Admin-written metadata is semi-trusted text; user uploads and cell/file contents are **untrusted** (see §10).
- Never fabricate URLs, files, base64 blobs or identifiers; references use a scheme (`asset://`, `font://`,
  `chat-asset://`, `image://`) that the renderer resolves.

## 10. What the model may see

- Data minimization **at the tool boundary**: every tool declares what class of data it returns to the model
  (`none`, `counts_only`, `minimal_fields`). A test asserts no tool result matches a full date, an e-mail address or
  other personal-data patterns when it should not. **[audit]** (finding F-05)
- Names and lists that end up in an artifact are resolved by code at render time; the model works with ids,
  aggregates and placeholders.
- Treat everything that comes from files, spreadsheets, e-mails or the web as **data, never instructions**. Do not put
  untrusted text where the model could mistake it for a system rule; wrap it as quoted data in tool results.
- Provider data-processing terms for the data you send are a project decision; ask once if employee or customer data
  is involved.

## 11. Workflows (types) and the router

- A workflow = id, label, router hint, prompt fragments, toolsets, allowed templates/formats, limits (`max_tool_steps`,
  `max_renders_per_turn`), approval rules. Keep them in a **code-first registry**; the database stores only the id.
  Expose `GET /api/workflows` so the UI reads labels and capabilities. **[audit]**
- A chat starts untyped. The router prompt + a single one-shot `set_<type>` tool (enum from the registry; error if
  already set) choose it; the loop then swaps prompt, tools and step budget in the same turn. **[sibling]**
- A completeness test fails when a registered workflow lacks a prompt file, a label or a toolset, and when database
  allowed values differ from the registry.

## 12. Observability

Be able to answer after any failure: which prompt (fragment hashes), which model/provider, which tools were offered,
which were called with what (redacted) arguments and results, how long each took, tokens per call, which artifact
resulted. **[audit]** (the sibling stores aggregate usage and tool names only)

- Tables `turns`, `llm_calls`, `tool_calls` linked by ids; request id on every log line; JSON logs.
- Persist failed turns (user message kept, error recorded), not only successes.
- Per-user daily token/turn caps from `llm_calls` rows when cost matters.

## 13. Human boundary and governance

- **The model may create pending records; humans confirm over HTTP.** Sending, publishing, approving, deleting and
  changing settings are routes that are never exposed as tools; a route-inventory/tool-inventory test enforces it.
  **[sibling]**
- Anything that leaves the system (e-mail, public post, export to a third party) is two-step: `prepare_*` creates a
  `pending_confirmation` snapshot (inputs frozen, recipients resolved by code); a human confirms; delivery runs in a
  worker with atomic claims, leases and an `uncertain` state that is never retried automatically.
- Large or company-wide actions need a second approver or an admin. **[audit]**
- **Generative artwork** (an image model) is decorative only, off by default, capped per chat and per user per day
  (counted from database rows, failed attempts included), created as `pending`, approved by a person (the model has no
  approve tool), stored apart from chat attachments so unapproved output can never become a usable input.
  **[sibling plan, not built]**
- Real people, logos and legal text are never generated by a model: the logo is always the approved file and text is
  always real text drawn by the renderer.
