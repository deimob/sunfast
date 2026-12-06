---
name: harness-builder
description: Build an AI harness, meaning the code around an LLM that turns a chat request into a validated, versioned artifact (generated images, dashboards from uploaded Excel files, documents, emails or any typed output). Covers the bounded tool-calling agent loop, typed specs, validators, deterministic renderers, preview feedback to the model, partial-edit merges, immutable versions, human-approval boundaries, a provider-neutral LLM layer, scripted tests and real-model evals, following the internal-comm-studio practices. Use when the user asks to build, extend or review a harness, an agent loop, LLM tools, a "model fills a spec and code renders it" pipeline, or evals for one.
---

# Harness builder

Distilled from `internal-comm-studio` (`AGENTS.md` directives 9-12 and 17; `backend/src/services/harness/*`,
`services/images/*`, `services/llm/*`, `backend/evals/*`, `backend/docs/2026-12-01-ai-harness-architecture-audit.md`,
`backend/docs/IMAGE_GENERATION_PLAN.md`). The reference stack is FastAPI + SQLAlchemy + Pillow + React/SSE with a
Gemini/Claude provider layer. On another stack keep the behaviours and translate the code.

**What "harness" means here.** The model never produces the final artifact. It fills a typed spec through tools; code
validates, renders, stores and versions it, and shows the result back to the model. **A prompt asks; the harness
guarantees.** Everything that must always hold lives in code and tests, not in prompt text.

**How to read the user's request.** "A harness for X" asks for the contract in `references/harness-contract.md`
applied to purpose X. The purposes differ (images, dashboards from Excel, ...) but the expectations do not. The
purpose-specific part is a **profile**; see §0.3.

Tags: **[sibling]** implemented in internal-comm-studio. **[audit]** recommended by the sibling's own audit but not
implemented there. **[proposal]** mine, not a sibling practice (the dashboard profile is entirely a proposal).

## 0. Before writing code

### 0.1 Read the repo, then ask only what it cannot answer

1. Read the target project's `AGENTS.md` / `CLAUDE.md` first; its directives beat this file. Look at what exists (LLM
   layer, specs, renderers, tests, evals, frontend). Do not ask what the repo answers.
2. Ask in **one message, at most three questions**, each with a recommended default, only for what is still unknown:
   - **Purpose and artifact**: what does the harness produce, who consumes it, and is there a profile for it (images,
     dashboards from Excel)? If not, fill the profile card in `references/profile-card.md` together with the user.
   - **Stack and providers**: backend/frontend/storage and which LLM providers (default: FastAPI + SQLAlchemy +
     Postgres, React with SSE chat, Gemini default and Claude switchable behind a neutral layer).
   - **User-facing language** of prompts, tool errors and UI (no default: ask; the sibling's Mexican Spanish is
     project-specific).
   Everything else (side effects, limits, retries) takes the defaults in the contract and goes in the PR/plan as one
   line each. The default for side effects is **none**: nothing leaves the system without a human action.
3. If the harness will have users or roles, use the `login-systems` skill for that part; do not rebuild auth here.

### 0.2 Scope ladder: build only the levels requested

| Level | Builds | Read |
|---|---|---|
| **H1 Skeleton** | Neutral LLM facade, typed spec (`extra="forbid"`), validator (errors vs warnings), deterministic renderer, immutable versioned storage, `get_current_*` and `save_*` tools, bounded agent loop, state object, SSE events, scripted tests with a fake LLM | `harness-contract.md` §1-6, `code-patterns.md`, `testing-and-evals.md` §1-2 |
| **H2 Feedback and iteration** | Preview returned to the model inside the tool result, render cap per turn, partial-merge edits, "viewed version" base, review notes, reference-only trace | `harness-contract.md` §7-8, `code-patterns.md` §5-6 |
| **H3 Grounded inputs** | Allowlisted inputs (assets, datasets), `list_*`/`inspect_*` tools, metadata measured in code, data minimization toward the model | `harness-contract.md` §9-10 |
| **H4 Evals and golden tests** | Scenario runner with the real model, synthetic inputs with known answers, checks, golden renders/snapshots, run on both providers | `testing-and-evals.md` §3-5 |
| **H5 Multi-workflow and governance** | Router + workflow registry, per-workflow prompts/tools/limits, telemetry, human-approval gates, generative capabilities with approval | `harness-contract.md` §11-13 |

How to choose and proceed:
- **The user named the scope or purpose** ("image harness with evals", "dashboards from Excel, just the spec and
  renderer"): build exactly that, without re-asking.
- **The prompt is vague** ("build a harness"): ask the §0.1 questions, then build **H1 and H2** for the chosen
  profile, and stop.
- **Never build beyond the requested level**, and never open the references of a level that is out of scope.
- **After each level**, run that level's tests, then report in a few lines: what exists, what was verified, what was
  deliberately not built. When the scope was inferred, ask before starting the next level.
- Later requests are the next level. Do not rebuild earlier ones; read the existing code before extending it.

### 0.3 Purpose profiles

A profile fixes the purpose-specific parts of the contract. Read only the one that applies.

| Profile | File | Status |
|---|---|---|
| Images from a typed spec (templates, assets, fonts, contrast, text fit) | `references/profile-images.md` | **[sibling]** (the sibling's best subsystem) |
| Dashboards from uploaded Excel/CSV files, consistent across datasets | `references/profile-dashboards.md` | **[proposal]** same principles, not implemented anywhere yet |
| Any other purpose | `references/profile-card.md` | template to fill before coding |

## 1. Non-negotiable behaviours (the contract in one page)

Details and rationale in `references/harness-contract.md`.

1. **Spec, not artifact.** The model returns a typed spec (Pydantic, `extra="forbid"`, enums, length limits). Code
   renders. The model never writes final HTML/SVG/PNG/chart code or free-form numbers that end up in the artifact. **[sibling]**
2. **Invariants live in code.** Allowlists, limits, grounding, privacy and approval are validators, schema constraints
   and tool results, never prompt sentences alone. **[sibling]**
3. **Validation speaks to the model.** Errors are messages that say *what to change*, returned as a tool error so the
   model self-corrects inside a bounded step budget. Measurements that need judgment are **warnings** on a success. **[sibling]**
4. **The model sees its work.** The tool result for a successful save carries a preview (image) the model reviews,
   with a render/step cap per turn. Images only go in successful tool results (Claude rejects them in errors). **[sibling]**
5. **Edits are partial merges** over the version the user is viewing; an empty value removes a field; a flag starts
   from scratch. Do not regenerate whole artifacts to change one thing. **[sibling]**
6. **Artifacts are immutable and reproducible**: each version stores its spec, the rendered file, warnings and the
   inputs used. A later render of the same spec gives the same output (golden tests). **[sibling]**
7. **Grounded inputs only.** The model references inputs by id from an allowlist the tools return; it never invents
   URLs, files, columns or values. Measurable properties of an input are computed in code and handed to the model. **[sibling]**
8. **Read-only or create-pending powers.** The model has no tool to send, publish, approve, delete or change
   settings. A human triggers those over a non-LLM route. **[sibling]**
9. **Provider-neutral LLM layer.** Business code passes intent (`task`, `creativity`, `reasoning`, tools); SDK imports
   and quirks live only in adapters, enforced by a test. **[sibling]**
10. **Prompts encode principles, not test cases.** Never paste names, phrases, values or colours from a test chat
    into a prompt, tool description or validator message. **[sibling]**
11. **Prompt changes are measured.** Add the failing eval scenario first (with different wording and inputs), then
    fix, then run the evals on every supported provider more than once. Never loosen a check to pass. **[sibling]**
12. **No invented defaults.** Missing configuration is an explicit error naming the variable; no `a or b or c`
    fallback chains for values whose source is unknown. **[sibling]**
13. **A turn owns its resources.** A streamed turn opens its own DB session and reloads rows by id; the request's
    session is closed before the stream runs. **[audit]** (the sibling had this bug, finding F-01)
14. **Every turn is reconstructable.** Record model, prompt fragment hashes, tools offered, tool arguments (redacted),
    latency, tokens and artifact ids. **[audit]** (the sibling only stores names and ok flags)

## 2. Workflow (applies within each level; skip steps a level does not need)

1. **Profile**: pick or fill the purpose profile; write the spec fields, validator rules and renderer inputs.
2. **Spec + validator + renderer** with unit tests, no LLM involved. Add golden renders/snapshots now.
3. **Storage**: immutable version table (`session_id`, `version`, `spec`, file path, `validation_report`, `created_by`).
4. **Tools**: `get_current_*`, `save_*` (+ `list_*`/`inspect_*` for H3), each a handler `(state, args) -> ToolResult`.
5. **LLM layer**: neutral request/response types, task defaults, adapters, import-guard test.
6. **Agent loop**: bounded steps, event stream, error boundary, persisted reply.
7. **Prompts**: base policy + workflow guide + runtime block, as files in git; principles only.
8. **Scripted tests** with a fake `llm_generate_fn`; then, at H4, **evals** against the real models.
9. **Docs**: update the harness guide and the evals README when behaviour changes; paths mentioned must exist.

## 3. Conventions inherited from the sibling

- Business code in `services/`, routes in `api/` (thin), prompts in `prompts/*.md`, evals in `evals/` (outside `src/`).
- Files and functions stay small (400/600 lines, 80/120 per Python function); split by responsibility, never `part2`.
- One boundary per integration translates errors into `{code, message}`; never put raw exceptions or upstream bodies
  into user-visible text.
- One clock helper for "now" (naive UTC), formatted for people in the business timezone.
- Targeted tests while working; the full security and harness suites before finishing when routes, uploads, DB roles
  or rendering changed. Conventional Commits in English, atomic commits, no AI footers unless the project asks.
- Seeders are insert-only; data changes go in migrations.

## 4. Known gaps in the sibling (do not copy blindly)

From its own audit (2026-12-01); the skill encodes the target, not the as-is.

| Gap | Sibling finding | What this skill does instead |
|---|---|---|
| Turn writes lost because the DB session closes before the stream runs | F-01 | Contract rule 13, `code-patterns.md` §7 |
| Tool arguments not validated against their schemas; hand-written JSON Schema duplicates Pydantic | F-08 | Pydantic args model per tool, schema generated from it |
| No per-call telemetry | F-09 | Rule 14, `harness-contract.md` §12 |
| Truncation undetected, no timeouts, no structured outputs | F-10 | Map `max_tokens` to a `Truncated` error, set timeouts, offer `generate_structured` |
| Workflow = string scattered over ~12 places | F-07 | Code-first workflow registry at H5 |
| Tool exceptions abort the turn after earlier commits | F-19 | Catch per tool and return a tool error |
| Blocklist validators for model-written HTML | F-04, F-06 | Do not let the model write final markup; allowlist if you must validate it |
| Hand-copied brand tokens across prompts and code | F-15 | One tokens module that prompts and renderers read |

## 5. References

- `references/harness-contract.md`: the expectations in full, grouped by layer (read for H1 onwards).
- `references/code-patterns.md`: Python templates for state, tools, spec merge, save pipeline, agent loop, prompt loader.
- `references/testing-and-evals.md`: scripted tests, golden tests, real-model evals, rules for changing prompts.
- `references/profile-images.md`: image-generation profile **[sibling]**.
- `references/profile-dashboards.md`: Excel-to-dashboard profile **[proposal]**.
- `references/profile-card.md`: template for a new purpose.
- `references/checklist.md`: pre-merge checklist.
