# Testing and evals

Sources: `internal-comm-studio/backend/tests/*` (`test_image_harness.py`, `test_tool_trace.py`, `test_golden_renders.py`,
`test_image_evals.py`, `test_image_validator.py`, `test_harness_and_dispatch.py`, `tests/security/*`), `backend/evals/*`,
`AGENTS.md` directive 17.

Split by what each layer can prove:

| Layer | Proves | Runs | Needs a model |
|---|---|---|---|
| §1 Deterministic tests | spec, validator, renderer, merge, state machine, privacy, guards | every commit | no |
| §2 Scripted conversations | the loop, tools, caps, events, persistence behave as a model's tool calls drive them | every commit | no (fake LLM) |
| §3 Golden renders | the renderer's output did not drift | every commit | no |
| §4 Evals | the **model** composes well with new inputs and wording | before prompt/tool/model changes | yes (both providers) |

Rule: **deterministic where possible, model-based where judgment is needed, human approval always for outward
actions.** Never use an eval to check something a validator could check.

## 1. Deterministic tests (H1)

- **Spec**: unknown field rejected (`extra="forbid"`), enums, length limits, list caps.
- **Validator**: one test per rule (unknown template, text too long, unresolved placeholder, input not allowed, font
  rules, contrast warning, upscale warning). Errors say what to change and list valid options.
- **Renderer**: output size and format, text fitting, each template and format. No network, no model.
- **Merge**: replace, remove with empty value, key-by-key merge of grouped fields, list replacement
  (`test_merge_spec_replaces_removes_and_merges_style`).
- **Storage**: version increments, file written only after validation, no orphan file when the insert fails, a version
  from another chat is rejected by the API.
- **Tool inventory**: artifact tools exist only for artifact workflows (`test_image_tools_exist_only_for_image_types`);
  **no tool named send/approve/delete/settings** is registered for any workflow; unknown tool → error result.
- **LLM layer**: SDKs imported only inside `adapters/` (a tree-scan test); adapters pass images inside successful tool
  results; `Truncated` raised on a max-tokens stop; sampling parameters are never sent to providers that reject them.
- **Privacy**: no tool result returned to the model matches a full date or an e-mail pattern when the tool's policy
  says otherwise.
- **Prompts**: each workflow has its prompt file; only artifact workflows mention artifact tools
  (`test_only_image_type_prompts_explain_images`); documentation paths exist.
- **Trace**: only references are recorded, never free text the model wrote (`test_only_references_are_recorded`).

## 2. Scripted conversations with a fake LLM (H1, H2)

Run the real `run_harness_turn` with an injected `llm_generate_fn` that returns prepared `LLMResponse`s. Assert on the
events, the database and the tool results the model would have received.

```python
def scripted(*responses):
    it = iter(responses)
    seen = []
    def llm(req):
        seen.append(req)                       # inspect what the model was shown at each step
        return next(it)
    llm.seen = seen
    return llm

def call(name, **arguments):
    return LLMResponse(text="", tool_calls=[ToolCall(id=f"c-{name}", name=name, arguments=arguments)])

def say(text):
    return LLMResponse(text=text)
```

Tests to ship (from the sibling's `test_image_harness.py`):

| Test | Asserts |
|---|---|
| `test_model_sees_its_render_and_corrects_only_what_changes` | the second step's request contains a tool result with an image; a partial `spec` edits only what changed |
| `test_changes_start_from_the_version_the_user_is_viewing` | with `viewed_id=v2`, the new version is built from v2, not v3 |
| `test_only_successful_renders_count_toward_the_limit` | failed saves do not consume the cap; the 4th successful save returns the cap message |
| `test_warnings_still_return_the_preview_as_a_success` | warnings → `is_error=False` and an image |
| `test_start_new_does_not_inherit_the_previous_image` | `start_new=true` ignores the base |
| `test_review_note_escalates_contrast_warnings...` | the note changes with `renders_left` |
| `test_harness_self_corrects_hallucinated_asset` | invalid reference → tool error → corrected call succeeds within the step budget |
| `test_a_streamed_turn_persists_session_changes` | the turn that chooses the workflow leaves it persisted when read from a **fresh** session (F-01 regression) |
| step limit | a script that never stops ends with the fixed limit message and a persisted reply |
| LLM error | `LLMError` becomes an `error` event, the user message stays saved |
| exception in a tool | becomes a tool error, the turn continues |

Pattern: scenario scripts live next to the test; helper builders (`image_helpers.py`) create specs and assets; a
`conftest.py` provides `db_session`, `sample_user`, temp storage dirs and a **role guard** that fails a test whose app
code runs with owner rights when the project uses least-privilege DB roles.

## 3. Golden renders (H4)

Regression test for the renderer: `template × theme × size` rendered from fixed specs and compared with images committed
under `tests/fixtures/golden_renders/`.

- Tolerance for antialiasing: mean per-channel difference ≤ 0.5 and changed-pixel ratio ≤ 0.5% (a pixel counts as
  changed when any RGB channel differs by more than 4). Size and mode must match exactly.
- Use a **bundled neutral test font and a fixed test brand record** for goldens (the sibling bundles one font file under
  `src/assets/fonts`), so results depend neither on the machine nor on any real brand.
- Regenerating goldens is a deliberate act with a reviewed diff, never an automatic step in CI.
- For non-image artifacts (dashboards), snapshot the **resolved render model** (JSON) and, if charts are drawn, an
  image per chart type; same rules.

## 4. Real-model evals (H4)

Folder `backend/evals/` (not under `src/`): `scenarios.py`, `checks.py`, `backgrounds.py` (synthetic inputs),
`runner.py`, `run_<purpose>_evals.py`, `README.md`, and a network-free `tests/test_<purpose>_evals.py` that checks the
runner and the checks themselves.

**Scenario** (frozen dataclass): `id`, `workflow` (or `None` for an untyped start), `user_text`, optional synthetic
input key, `checks: tuple[Check, ...]`, optional `library` of inputs with their own role/title/notes.

**Check** = `(RunResult) -> (passed: bool, detail: str)`. `RunResult` carries the final workflow, the reply, the final
spec, warnings, measured metrics (e.g. `subject_overlap`) and any error. Provide small reusable checks:
`artifact_saved`, `no_artifact` (must ask instead of inventing), `asks_question`, `type_is(...)`, `uses_input`,
`input_is(name)`, `spec_value("layout.text_column", allowed)`, `block_value(text, key, allowed)`, `readable`,
`reply_lacks(...)`, `reply_mentions(...)`, plus a **measurement** check computed from the output
(`text_clear_of_subject`: re-render the design over a subject mask and measure overlap).

**Inputs are synthetic and carry the ground truth.** Backgrounds are generated in code and ship with a mask of the
subject (magenta); for data harnesses, workbooks are generated with **known answers** (the expected total, the
expected top category) so a check can compare the artifact's numbers with pandas. Never use a screenshot or a
production file.

**Isolation**: each scenario gets its own temporary SQLite database and storage folders, set through environment
variables **before** importing the app; never the app database or real secrets. Seed settings, a user, the logo/brand
asset and the scenario's inputs. Run the real `run_harness_turn` with the real provider `generate` function.

**Recorder**: wrap the LLM function to keep every tool call and a trimmed copy of each result, so a failure can be
diagnosed instead of guessed (`--out dir` writes the final render, the spec, the reply and the call log per scenario).

**CLI**: `python -m evals.run_<purpose>_evals --provider gemini|claude --model <id> [--only id1,id2] [--out dir]`;
prints pass/fail per check with its detail; **exit code 1 when any check fails**. Needs the provider's API key.

**Interpreting results**: models are not deterministic. Repeat an isolated failure before concluding; a *pattern* of
failures is a prompt or tool problem. Run on **every supported provider** and more than once; target ≥ 90% over 3 runs
on both default models before merging a prompt change. **[audit]** target; the sibling states "more than once".

## 5. Changing a prompt, a tool or a model

1. **Reproduce first**: add a scenario that shows the behaviour with *different* wording and inputs from the chat that
   revealed it. Confirm it fails.
2. **Fix at the right layer**: invariant → validator/schema/tool result; judgment → prompt principle. Never paste the
   failing chat's names, phrases, colours or values into a prompt, tool description or validator message.
3. Run the new scenario and the whole suite on both providers, repeated.
4. **Never loosen a check to make it pass.** Change a check only when the model's output was correct according to the
   prompt, and say why in the commit message.
5. A model or provider change triggers the same run before it becomes the default.
6. Keep the evals README current: when to run, how to run, how it is measured, how to add a scenario.

## 6. CI

- Backend job with the database/cache services the tests need, dummy values for provider keys (the suite never calls
  providers), then: lint, the security suites, harness tests, golden renders. Frontend: unit/guard tests.
- Evals are **not** in CI by default (they cost real calls); document the command in the PR description with results.
- Dependency upper bounds are pinned and tested (`tests/security_config/test_dependency_pins.py`) because adapters are
  sensitive to SDK changes.
