# Code patterns (Python / FastAPI / SQLAlchemy)

Domain-neutral templates derived from `internal-comm-studio/backend/src/services/harness/{state,tools,agent_loop,
image_tools}.py`, `services/images/service.py` and `services/llm/types.py`. Replace `Artifact`/`artifact` with the
purpose (`image`, `dashboard`). User-facing strings are shown in English; use the project's language. Section numbers
match the scope ladder: §1-4 H1, §5-6 H2, §7 H1 loop.

## 1. LLM types (provider-neutral)

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

Provider = Literal["gemini", "claude"]
CreativityIntent = Literal["deterministic", "balanced", "creative"]
ReasoningIntent = Literal["minimal", "low", "medium", "high"]


class LLMTask(str, Enum):
    ARTIFACT_AUTHOR = "artifact_author"
    SESSION_TITLE = "session_title"
    ASSET_DESCRIPTION = "asset_description"
    PING = "ping"


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, Any]          # JSON Schema generated from the Pydantic args model


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    name: str
    content: str                          # JSON text
    is_error: bool = False
    image_bytes: Optional[bytes] = None   # only on success: Claude rejects images in error results
    image_mime_type: Optional[str] = None


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime_type: str


@dataclass
class LLMMessage:
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    images: List[ImagePart] = field(default_factory=list)
    tool_calls: List[ToolCall] = field(default_factory=list)
    tool_results: List[ToolResult] = field(default_factory=list)
    raw_provider_parts: Any = None        # opaque provider data (e.g. thought signatures) kept across tool turns


@dataclass
class LLMRequest:
    task: LLMTask
    model: str
    system: str
    messages: List[LLMMessage]
    provider: Optional[Provider] = None
    tools: List[ToolSpec] = field(default_factory=list)
    creativity: Optional[CreativityIntent] = None
    reasoning: Optional[ReasoningIntent] = None
    max_output_tokens: Optional[int] = None


@dataclass
class LLMResponse:
    text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    provider: Provider = "gemini"
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: Optional[str] = None
    raw_provider_parts: Any = None


class LLMError(RuntimeError): ...
class LLMConfigurationError(LLMError): ...
class LLMAuthError(LLMError): ...
class LLMRateLimitError(LLMError): ...
class LLMOverloadError(LLMError): ...
class LLMRefusal(LLMError): ...
class LLMTruncated(LLMError): ...         # adapters MUST raise it on a max-tokens stop reason (sibling never did)
```

Task defaults (the only place where creativity/reasoning/size are chosen):

```python
@dataclass(frozen=True)
class TaskDefaults:
    creativity: CreativityIntent
    reasoning: Optional[ReasoningIntent]
    max_output_tokens: Optional[int] = None

TASK_DEFAULTS = {
    LLMTask.ARTIFACT_AUTHOR: TaskDefaults("balanced", "low", 8192),
    LLMTask.SESSION_TITLE: TaskDefaults("deterministic", "minimal", 512),
    LLMTask.ASSET_DESCRIPTION: TaskDefaults("balanced", "low", 1024),
    LLMTask.PING: TaskDefaults("deterministic", "minimal", 128),
}
```

## 2. Per-turn state and the result helper

```python
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

@dataclass
class HarnessState:
    db: Any                                   # the turn's own Session
    user: Any
    session: Any
    settings: Optional[Any]
    saved_artifact: Optional[Any] = None      # last version created in this turn
    viewed_artifact_id: Optional[int] = None  # the version on the user's screen
    renders: int = 0
    trace: List[Dict[str, Any]] = field(default_factory=list)


ToolHandler = Callable[[HarnessState, Dict[str, Any]], "ToolResult"]


def json_result(name, payload, *, is_error=False, image=None, image_mime_type=None):
    """The dispatcher fills in tool_call_id."""
    return ToolResult(
        tool_call_id="", name=name, content=json.dumps(payload, ensure_ascii=False), is_error=is_error,
        image_bytes=image, image_mime_type=image_mime_type if image else None,
    )
```

## 3. Tool registry and dispatcher

```python
from dataclasses import replace

def _toolsets(workflow_id: Optional[str]):
    if workflow_id is None:                    # untyped chat: the model can only choose the type
        return ((TYPE_TOOL_SPECS, TYPE_TOOL_HANDLERS),)
    return EVERY_WORKFLOW + WORKFLOW_TOOLSETS.get(workflow_id, ())


def tool_specs_for(workflow_id):
    return [spec for specs, _ in _toolsets(workflow_id) for spec in specs]


def execute_tool(state: HarnessState, call: ToolCall) -> ToolResult:
    handler = next((h[call.name] for _, h in _toolsets(state.session.workflow) if call.name in h), None)
    if handler is None:
        result = json_result(call.name, {"error": f"Unknown tool: {call.name}"}, is_error=True)
    else:
        try:
            result = handler(state, call.arguments)
        except Exception as exc:               # [audit F-19] never crash the turn from inside a tool
            logger.error("Tool %s failed: %s", call.name, type(exc).__name__)
            result = json_result(call.name, {"error": "The tool failed. Try again or answer without it."}, is_error=True)
    return replace(result, tool_call_id=call.id)
```

Arguments are validated by a Pydantic args model **before** the handler: `Args.model_validate(call.arguments)`; a
`ValidationError` becomes a tool error with the field messages (see §5).

## 4. Spec, JSON Schema and merge

```python
from typing import Literal, get_args
from pydantic import BaseModel, ConfigDict, Field

Theme = Literal["dark", "light", "accent"]

class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["headline", "title", "body", "caption"]
    text: str = Field(max_length=300)

class ArtifactSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str
    theme: Theme = "dark"
    blocks: list[Block] = Field(default_factory=list, max_length=8)


def choice(values, description):
    return {"type": "string", "enum": list(get_args(values)), "description": description}
```

Generate the tool schema from the model (`ArtifactSpec.model_json_schema()` passed through a provider-safe
converter) instead of writing it by hand; specialise it per workflow (only its templates and fields).

```python
GROUPED_FIELDS = ("style", "layout")          # merged key by key, not replaced as a whole

def merge_group(base, changes):
    merged = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            value = merge_group(merged[key], value)
        if value in (None, "") or value == {}:
            merged.pop(key, None)             # empty removes: the default applies again
        else:
            merged[key] = value
    return merged


def merge_spec(base, changes):
    merged = dict(base)
    for key, value in changes.items():
        if key in GROUPED_FIELDS and isinstance(value, dict):
            merged[key] = merge_group(merged.get(key) or {}, value)
        elif value is None or value == "":
            merged.pop(key, None)
        else:
            merged[key] = value               # lists replace as a whole
    return merged
```

## 5. The save pipeline (service, no LLM inside)

```python
class ArtifactError(ValueError):
    """The artifact cannot be created; `errors` say what to change."""
    def __init__(self, errors: List[str]):
        super().__init__(" ".join(errors))
        self.errors = errors


def create_artifact(db, *, session, raw_spec, change_summary, created_by="ai", parent=None) -> "ArtifactDraft":
    allowed_inputs = list_allowed_inputs_for_session(db, session)          # assets / datasets / fonts
    checked = validate_spec(raw_spec, allowed_inputs)                      # -> .spec .errors .warnings .inputs_used
    if checked.spec and checked.spec.template_id not in TEMPLATES_BY_WORKFLOW[session.workflow]:
        checked.errors.append(f"In this chat use one of: {', '.join(TEMPLATES_BY_WORKFLOW[session.workflow])}.")
    if not checked.valid:
        raise ArtifactError(checked.errors)
    try:
        rendered = render(checked.spec, checked.resolved)                  # deterministic; may raise RenderError
    except RenderError as exc:
        raise ArtifactError([str(exc)]) from exc

    latest = latest_artifact(db, session.id)
    relative_path = f"{slugify(session.id)}/{uuid.uuid4().hex}.png"
    absolute_path = resolve_safe_path(generated_dir(), relative_path)
    os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
    with open(absolute_path, "wb") as fh:
        fh.write(rendered.bytes)
    draft = ArtifactDraft(
        session_id=session.id, version=(latest.version + 1) if latest else 1,
        spec=checked.spec.model_dump(mode="json"), storage_path=relative_path,
        validation_report={"warnings": dedupe(checked.warnings + rendered.warnings), "inputs_used": checked.inputs_used},
        change_summary=change_summary.strip()[:300], created_by=created_by,
    )
    try:
        db.add(draft); db.flush(); db.commit()
    except Exception:
        db.rollback()
        os.remove(absolute_path)               # no orphan files
        raise
    return draft
```

## 6. The save tool (feedback loop)

```python
MAX_RENDERS_PER_TURN = 3
PREVIEW_MIME_TYPE = "image/jpeg"

def _save_artifact(state: HarnessState, args):
    name = "save_artifact"
    if state.renders >= MAX_RENDERS_PER_TURN:
        msg = f"You already made {MAX_RENDERS_PER_TURN} versions this turn. Answer with what exists and wait for feedback."
        return json_result(name, {"ok": False, "errors": [msg]}, is_error=True)
    changes = args.get("spec")
    if not isinstance(changes, dict) or not changes:
        return json_result(name, {"ok": False, "errors": ["The 'spec' object is missing."]}, is_error=True)

    base = None if args.get("start_new") else current_artifact(state)   # turn render > viewed > latest
    try:
        draft = create_artifact(
            state.db, session=state.session,
            raw_spec=merge_spec(base.spec if base else {}, changes),
            change_summary=str(args.get("change_summary") or "Update"), parent=base,
        )
    except ArtifactError as exc:
        return json_result(name, {"ok": False, "errors": exc.errors,
                                  "hint": "Fix what is listed and call save_artifact again."}, is_error=True)

    state.saved_artifact = draft
    state.renders += 1
    left = MAX_RENDERS_PER_TURN - state.renders
    # Warnings are not errors: Claude accepts images only in successful tool results.
    return json_result(
        name,
        {"ok": True, **describe(draft), "renders_left": left, "note": review_note(draft, left)},
        image=read_preview(draft), image_mime_type=PREVIEW_MIME_TYPE,
    )


def review_note(draft, renders_left) -> str:
    """What to do next, computed from measurements instead of left to the model's memory."""
    low = [w for w in draft.validation_report.get("warnings", []) if "low contrast" in w]
    if not low:
        return "Review the attached preview before answering."
    if renders_left > 0:
        return "Contrast warnings remain. Unless the user asked for it, restore the automatic effect or change that text colour."
    return "Contrast warnings remain and no versions are left this turn: tell the user in your answer."


def current_artifact(state):
    if state.saved_artifact is not None:
        return state.saved_artifact
    if state.viewed_artifact_id is not None:
        viewed = get_session_artifact(state.db, state.session.id, state.viewed_artifact_id)
        if viewed is not None:
            return viewed
    return latest_artifact(state.db, state.session.id)
```

Trace detail: references only.

```python
def trace_detail(call: ToolCall) -> Optional[str]:
    args = call.arguments or {}
    value = {"inspect_asset": args.get("slug"), "read_guide": args.get("topic"),
             "set_workflow": args.get("workflow")}.get(call.name)
    if call.name == "save_artifact" and isinstance(args.get("spec"), dict):
        value = args["spec"].get("background_ref") or args["spec"].get("template_id")
    return (str(value).strip()[:160] or None) if value else None
```

## 7. The agent loop

```python
MAX_TOOL_STEPS = 7
MAX_ARTIFACT_TOOL_STEPS = 10      # read inputs + up to three renders + the reply
MAX_HISTORY_MESSAGES = 24

def run_harness_turn(db, *, user, session, user_text, attachment_ids=None, viewed_artifact_id=None,
                     llm_generate_fn=None, llm_stream_fn=stream, title_generate_fn=None):
    settings = db.get(StudioSettings, 1)
    provider, model = resolve_model(session, settings)          # explicit error if unset; no fallback chain
    messages = build_conversation_messages(db, session, user_text, attachment_ids or [])
    messages[-1].text += viewed_note(db, session, viewed_artifact_id)

    db.add(ChatMessage(session_id=session.id, role="user", content=user_text))
    session.last_message_at = clock.utcnow()
    db.commit()                                                   # the user's message survives any failure

    state = HarnessState(db=db, user=user, session=session, settings=settings, viewed_artifact_id=viewed_artifact_id)
    system_prompt, tools, max_steps = turn_setup(session, settings, user)
    steps = total_in = total_out = 0
    final_text, final_streamed = "", False
    try:
        while steps < max_steps:
            steps += 1
            req = LLMRequest(task=LLMTask.ARTIFACT_AUTHOR, model=model, provider=provider,
                             system=system_prompt, messages=messages, tools=tools)
            resp, streamed = yield from invoke_model_step(req, llm_generate_fn, llm_stream_fn)
            total_in += resp.input_tokens; total_out += resp.output_tokens
            if resp.tool_calls:
                if streamed:
                    yield {"event": "text_reset", "data": {}}
                messages.append(LLMMessage(role="assistant", text=resp.text, tool_calls=resp.tool_calls,
                                           raw_provider_parts=resp.raw_provider_parts))
                results: List[ToolResult] = []
                before = session.workflow
                yield from run_tool_calls(state, resp.tool_calls, results)   # tool_start / tool_result / *_updated
                messages.append(LLMMessage(role="tool", tool_results=results))
                if session.workflow != before:                              # type just chosen: new prompt, tools, budget
                    system_prompt, tools, extra = turn_setup(session, settings, user)
                    max_steps = steps + extra
                    yield session_meta(session)
                continue
            final_text = resp.text or default_reply(state)
            final_streamed = streamed and bool(resp.text)
            break
        else:
            final_text = "I reached this turn's tool limit. Review the current version or tell me how to continue."
    except LLMError as exc:
        logger.warning("LLM error (session=%s): %s", session.id, exc)
        yield {"event": "error", "data": {"message": str(exc)}}
        return
    except Exception as exc:
        logger.error("Unexpected harness error (session=%s): %s", session.id, type(exc).__name__)
        yield {"event": "error", "data": {"message": "An internal error occurred. Try again."}}
        return

    if not final_streamed and final_text:
        yield {"event": "text_delta", "data": {"delta": final_text}}
    yield {"event": "done", "data": store_reply(state, final_text, model, {"input_tokens": total_in, "output_tokens": total_out})}
```

The route that streams it (**[audit]** F-01: the request's DB session is already closed when the generator runs):

```python
@router.post("/{session_id}/messages/stream")
def stream_message(session_id: str, payload: SendMessageRequest,
                   current_user=Depends(get_current_user), db=Depends(get_db)):
    owned_session(db, session_id, current_user)            # authorize and 404 only
    user_id = current_user.id

    def events():
        stream_db = SessionLocal()                         # the turn owns its session
        try:
            user = stream_db.get(User, user_id)
            session = owned_session(stream_db, session_id, user)
            for evt in run_harness_turn(stream_db, user=user, session=session, user_text=payload.text):
                yield f"event: {evt['event']}\ndata: {json.dumps(evt['data'], ensure_ascii=False)}\n\n"
        finally:
            stream_db.close()

    return StreamingResponse(events(), media_type="text/event-stream")
```

Test it with a `TestClient` stream that calls the type tool, then assert the row in a **fresh** session.

## 8. Prompt loader

```python
def build_system_prompt(workflow_id, settings, user_name) -> str:
    base = read_text(PROMPTS / "harness_system.md")
    guide = read_text(PROMPTS / ("router.md" if workflow_id is None else f"types/{workflow_id}.md"))
    if workflow_id in ARTIFACT_WORKFLOWS:
        guide += "\n\n---\n\n" + read_text(PROMPTS / "design_guide.md")     # one shared guide, never copied per type
    runtime = (
        "\n\n## Session context\n"
        f"- **Today ({BUSINESS_TZ_NAME})**: {format_for_people(utcnow(), style='long_date')}\n"
        f"- **Active type**: {workflow_label(workflow_id)}\n"
        f"- **User**: {user_name}\n"
    )
    return f"{base}\n\n---\n\n{guide}{runtime}"
```

A missing file returns an empty string in the sibling; prefer failing loudly at startup (a test that every registered
workflow has its prompt file). Record `sha256` of each fragment per LLM call. **[audit]**
