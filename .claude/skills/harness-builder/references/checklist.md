# Pre-merge checklist: harness work

Tick every line or write why it does not apply in the PR description.

## Spec and validation
- [ ] Spec is Pydantic with `extra="forbid"`, enums, length and list limits; tool schema generated from it, specialised per workflow
- [ ] Tool arguments validated by an args model before the handler; same model reused by HTTP routes for the same operation
- [ ] Every rule that must always hold is a validator, schema constraint or tool result (not prompt text alone)
- [ ] Errors say what to change and list valid options; warnings are measured, not model opinions
- [ ] Defaults applied silently? No: each one is reported as a warning with the alternatives

## Render, storage, versions
- [ ] Renderer is deterministic and has golden tests (bundled fonts / stable snapshots)
- [ ] Versions are immutable; each stores spec, file, warnings, inputs used, `created_by`, `change_summary` ≤ 300
- [ ] File written after validation and render; removed if the insert fails; files deleted with the session
- [ ] Design/brand tokens live in one module read by renderers and prompts

## Tools and loop
- [ ] `get_current_*` and `save_*` exist; unknown tool returns an error result; exceptions inside a tool become tool errors
- [ ] No tool can send, publish, approve, delete or change settings; a test enforces it
- [ ] Bounded steps per workflow; render cap per turn counts only successes; limit messages are user-readable
- [ ] Successful save returns a preview image; warnings do not turn it into an error
- [ ] Edits are partial merges over the viewed version; `start_new` resets; empty value removes
- [ ] Trace records references only; no free text from the model or personal data
- [ ] The turn owns its DB session (streaming) and reloads rows by id; a test reads the result from a fresh session
- [ ] User message is committed before the model call; `LLMError` and unexpected errors become `error` events

## LLM layer and prompts
- [ ] Business code passes intent only; SDK imports confined to adapters (tree-scan test)
- [ ] Truncation mapped to an error; timeouts set; retries only for rate limit/overload
- [ ] Provider and model come from settings; no fallback chains; missing config names the variable
- [ ] Prompts are principles, not test cases; no names, phrases, colours or values copied from a test chat
- [ ] Prompt text matches what the harness actually does (no duplicated or fighting rules)

## Inputs and privacy
- [ ] The model only references inputs returned by `list_*`; the validator re-checks the allowlist
- [ ] Measurable input properties computed in code; model descriptions labelled; user notes shown verbatim
- [ ] Each tool declares what data class it returns to the model; privacy test passes
- [ ] File/cell/email contents are treated as untrusted data, never as instructions

## Governance
- [ ] Outward actions are two-step (prepare → human confirm → worker delivery with atomic claim)
- [ ] Generative or costly capabilities are off by default, capped from database rows, approval-gated
- [ ] Users, roles and permissions follow the `login-systems` skill

## Tests and evals
- [ ] Deterministic tests for spec, validator, renderer, merge, storage, tool inventory
- [ ] Scripted-conversation tests with a fake LLM for the loop, caps, viewed version and error paths
- [ ] Evals (if prompts, tools or models changed): scenario written first and seen failing, then fixed; run on every
      supported provider, more than once; no check loosened (or the reason is in the commit)
- [ ] Evals README and harness docs updated; every documented path exists

## Observability (if in scope)
- [ ] Turn, LLM call and tool call records with prompt fragment hashes, redacted arguments, latency, tokens, artifact ids

## Delivery
- [ ] Targeted tests run; full security and harness suites run when routes, uploads, roles or rendering changed
- [ ] Commits atomic, Conventional Commits, no unrelated files staged; scratch files deleted
