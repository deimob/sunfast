# Profile card: a new purpose

Fill this **with the user before writing code** (one line per row; propose defaults, ask only what you cannot infer).
It turns "a harness for X" into the contract of `harness-contract.md` applied to X. The finished card goes in the
project's docs (`docs/<purpose>-harness.md`) and its answers drive the validator, the evals and the prompts.

| # | Item | Question | Example (images) | Example (dashboards) |
|---|---|---|---|---|
| 1 | Artifact | What exactly is produced, in which formats, and who consumes it? | PNG posts, portrait/square | dashboard render from an Excel file |
| 2 | Spec | Which typed fields can the model set? What is it *not* allowed to set? | template, text, style, layout | template, tiles (measure, dimension, filters), format |
| 3 | Deterministic inputs | What must code compute or hold so the model never guesses? | asset zones, font metrics | column profile, types, PII class |
| 4 | Allowed references | What may the model reference, and where is the allowlist? | `asset://`, `font://` | dataset columns |
| 5 | Validator: errors | Which rules break the artifact or an invariant? | text over limit, input not allowed | unknown column, bad aggregation |
| 6 | Validator: warnings | Which measured qualities need judgment? | low contrast | empty tile, truncated labels |
| 7 | Renderer | Which deterministic code draws it, and what are its design tokens? | Pillow templates | chart registry + layout grid |
| 8 | Feedback signal | What does the model see after each save? | preview JPEG + warnings | preview + per-tile aggregates |
| 9 | Edit semantics | How are partial edits addressed? | key-by-key merge, block list replaced whole | tiles addressed by id |
| 10 | Versions | What is stored per version to reproduce it? | spec, file, inputs used | spec, dataset hash, schema fingerprint |
| 11 | Caps | Steps per turn, renders per turn, size limits | 10 / 3 | 10 / 3, row and file caps |
| 12 | Data the model may see | What class of data reaches the provider? | asset descriptions | profiles and aggregates only |
| 13 | Outward actions | Does anything leave the system? Who confirms? | none (publishing is human) | share/e-mail is a human route |
| 14 | Forbidden to the model | List the powers it never gets | drawing text, new colours | typing numbers, writing SQL |
| 15 | Golden tests | What is snapshotted? | PNG renders per template/theme/size | render-model JSON + chart SVGs |
| 16 | Evals | Synthetic inputs with known answers; checks; traps | backgrounds with subject masks | workbooks with known totals and traps |
| 17 | Workflows | One or several types? Router needed? | 4 creation types | maybe one |
| 18 | Language and tone | User-facing language and register | Mexican Spanish, "tú" | project decision |

Rules for the card:
- Row 2, 5 and 14 are written as **code** (types, validators, missing tools), not as prompt text.
- Row 12 decides what each tool declares as `pii_to_model`.
- Row 16 must contain at least one scenario where the right behaviour is **to ask** (missing data) and one where the
  right behaviour is to **refuse to invent** (an input that is not allowed).
- If a row cannot be answered, say so in the PR/plan as an open decision instead of choosing silently.
