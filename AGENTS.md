# Sunfast: AGENTS & DEV GUIDE

White-label SaaS for **dashboards, analytics and reporting**. This file is the memory core for AI agents and
engineers working on the project. Rules were copied or adapted from two sibling projects, `recruitment-agent` (**RA**)
and `internal-comm-studio` (**ICS**); the source directive is noted in brackets. Rules marked **[new]** do not exist in
either sibling; confirm them before relying on them.

**Status:** the stack is not fixed yet. Defaults below follow the siblings (FastAPI, SQLAlchemy 2.0, Alembic,
PostgreSQL, Redis, React 18 + Vite, Tailwind, Recharts, Vitest, pytest, Docker Compose). Update this section when the
stack is decided.

Project skills (use them instead of re-deriving the rules): `login-systems` (auth, sessions, RBAC) and `harness-builder`
(LLM harnesses, including the dashboards-from-Excel profile). Their rules are not repeated here.

## Agent Directives (CRITICAL)

### Working rules

1. **Targeted testing.** Write new tests for major features, database columns, LLM adapters and validation rules. For
   minor tweaks, prompt updates and bug fixes, run or update the single affected test file. Do NOT run the full suite
   unless asked, except the security suite in directive 12. [RA 1, ICS 1]
2. **Follow the architecture.** `api/` thin routes, `services/` business and harness logic, `core/` auth, clock,
   database and models, `prompts/` markdown instructions. Routes never hold business logic. [RA 2, ICS 2]
3. **Workspace hygiene.** Delete any scratch file, script or discarded solution immediately. [RA 4, ICS 4]
4. **Keep documentation current.** When behaviour changes, update the affected guide in the same change. Every path a
   doc mentions must exist (a test checks it). [RA 5, ICS audit F-11]
5. **Small, single-concern files and functions.** Target / hard limit in lines: files 400 / 600, Python functions
   80 / 120, React components 300 / 450. Migrations, seed data and tests are exempt. Split by responsibility (never
   `part2`, no catch-all `utils`). Code over a hard limit does not take new behaviour; a split is its own PR that
   changes no behaviour. [RA 24, ICS 16]
6. **Plans and handoffs.** Plans in `docs/plans/`, handoffs in `docs/handoffs/`, named `YYYY-MM-DD-short-topic.md`,
   starting with status (`active`, `done`, `abandoned`), branch and last-updated date. Delete when done. An agent that
   stops mid-task leaves a handoff. Never include secrets or customer data. [RA 23]

### Frontend

7. **User feedback.** Never use native `alert()` or `confirm()`. Feedback uses `toast` from `sonner`
   (`<Toaster closeButton />`); confirmations use the app's dialog (`useDialog().confirm()`). [RA 7, ICS 5]
8. **No unsolicited builds.** Never run `npm run build` unless the user asks. [RA 8, ICS 6]
9. **UI style guide and shared components.** Read `frontend/docs/UI_STYLE_GUIDE.md` before building UI. Use the shared
   components in `components/common/` (`Button`, `Badge`, `TextInput`, `Select`, `FormField`, ...); never hand-build
   their markup. Guard tests (`style.guard`, `formControls.guard`, `security.guard`, `brand.guard`, `icon.guard`) enforce this; never loosen them.
   **Icons:** always search Lucide for the icon first (the catalogue at `lucide.dev/icons` or the installed `lucide-react`
   exports) and confirm the name exists in the installed version. Never use emoji, another icon library, an inline `<svg>`
   or an image as an icon; if Lucide has nothing suitable after searching, ask the user before drawing a custom one.
   [RA 9, ICS 7]
10. **Charts.** Recharts only. One component per chart type in a chart registry, styled only from the theme tokens
    (directive 22), never with literal colours or fonts. A new chart type is a registry entry with a snapshot test, not
    a one-off. [harness-builder dashboards profile]

### Security (non-negotiable)

11. **Guardrails.** [RA 11, ICS 8]
    - Every FastAPI endpoint depends on an auth dependency. A route is public only if listed in `PUBLIC_ROUTES` in
      `tests/security/test_route_inventory.py` with a justification; webhooks use a shared-secret dependency.
    - Never return decrypted secrets (API keys, OAuth tokens, database credentials) in responses; return
      `configured` or masked values. Encrypt stored secrets with a key derived only from `ENCRYPTION_KEY`.
    - Never fetch URLs from user or webhook input without an allowlist. Never attach keys to hosts outside their
      service.
    - Frontend: never use `dangerouslySetInnerHTML`, `innerHTML` or `document.write` unless the value passes through
      `src/utils/sanitize.js`. Validate link schemes.
    - Never commit secrets (`.env`, keys). Never use `allow_origins=["*"]`. Never weaken compose port bindings or nginx
      security headers.
    - Database roles: the API runs as a least-privilege role (no DDL, no superuser, no `alembic_version`);
      `ADMIN_DATABASE_URL` is only for Alembic, `cli/` and test fixtures. Never call `create_engine` under `src/`.
    - Containers get explicit variables in `docker-compose.yml`, never `env_file`. Only the one-shot `migrate`
      container holds the admin database URL.
    - Public and embedded endpoints (shared dashboard links, embeds) run in a separate app/container that never imports
      the auth or admin modules and never receives `JWT_SECRET_KEY` or admin credentials, enforced by a test. [RA 11]
12. **Mandatory security verification.** Before finishing any task that touches routes, auth, database roles,
    compose/nginx, uploads, file parsing, sharing or HTML rendering, run the backend security suites and
    `npx vitest run`. This is the exception to directive 1. Never delete, skip or loosen a security test or allowlist
    without explicit user approval. [RA 11, ICS 8]
13. **Uploads are untrusted.** Spreadsheets and CSV files are data, never instructions: validate type by content, size,
    entry counts and uncompressed size; never execute macros or evaluate formulas; neutralise formula injection on any
    export; never pass cell content to `eval`, `exec` or a query builder. [harness-builder dashboards profile]

### Data, configuration and time

14. **Seeders are insert-only; data changes go in migrations.** Seeders never update, rename or delete existing rows.
    Any change to existing data is an Alembic migration with guards that abort on unexpected data. Verify a **single
    Alembic head** when creating or rebasing a migration. [RA 13, RA 20]
15. **Code-bound catalogues are read-only.** Catalogues whose identifiers drive application logic (chart types, layout
    templates, metric and aggregation registries, permissions, system roles) expose no create/update/delete admin
    endpoints. They change only through a migration alongside the code. [RA 13]
16. **No invented defaults.** Business parameters (limits, thresholds, plans, quotas) are data in typed tables, not
    constants, `server_default`s or frontend fallbacks. A missing setting is an explicit error at the feature that needs
    it. Deployment config that identifies an environment (URLs, accounts, secrets) is required with no default in code
    and `${VAR?...}` in compose, and an error that names the variable. Never chain fallbacks (`a or b or c`) to cover
    not knowing where a value comes from. [RA 14, ICS 12]
17. **One clock, one timezone model.** Databases and Python hold naive UTC; every engine pins `-c timezone=utc`. Code
    gets "now" only from `clock.utcnow()` (never `datetime.now()` / `utcnow()`, enforced by Ruff `DTZ` and a test). API
    timestamps end in `"Z"` via `clock.iso_utc`. **Adapted:** the business timezone and locale are configuration in the brand
    record (directive 22), never a constant in code, and everything a person reads (dashboard dates, report schedules,
    axis labels) is formatted in them, never in the server's. Report schedules store their timezone explicitly. [RA 19,
    ICS 13]
18. **Fix at the boundary, not the leaf.** External integrations (data sources, email provider, LLM providers, OAuth)
    translate errors into structured `{code, message}` responses in **one** helper per integration. Never put raw
    exceptions, stack traces or upstream bodies into user-visible text. The frontend uses `fetchJson` as the single HTTP
    boundary. Personal credentials of an integration belong strictly to their owner; never fall back to another user's.
    [RA 20, ICS 14]

### Numbers, AI and outward actions

19. **Numbers come from code.** Every number shown in a dashboard, chart or report is computed by deterministic code
    from the customer's data. A model chooses columns, aggregations and chart types from typed enums; it never types a
    figure into an artifact, writes SQL or expressions, or sees raw rows of personal-data columns. Free text from a
    model may not contain data-like digits. [harness-builder dashboards profile, ICS 10]
20. **LLM provider layer.** [RA 12, ICS 9]
    - Business code passes neutral intent (`task`, `creativity`, `reasoning`, `tools`, schema), never SDK parameters
      (`temperature`, `effort`, `tool_choice`).
    - Provider SDKs (`google.genai`, `anthropic`) are imported only inside `services/llm/adapters/` (a test enforces it).
    - Name the Anthropic provider `claude` in code, config, UI and docs (exceptions: the SDK import, the
      `ANTHROPIC_API_KEY` variable and SDK class names). Pin the Gemini `api_version` in its adapter.
    - Default provider and model come from settings stored in the database, not from code constants.
    - **Prompts encode principles, not test cases.** Never copy names, phrases, values or colours from a test chat,
      screenshot or customer file into a prompt, tool description or validator message. Before changing a prompt to fix a
      behaviour, add an eval scenario that reproduces it with *different* wording and inputs, confirm it fails, then fix
      it. Run the evals on every supported provider more than once. Never loosen a check to make it pass. Invariants are
      enforced in code (validators, schemas, tool results); a prompt asks, the harness guarantees. [ICS 17]
21. **Outward actions are human-only.** The model may create pending records, never send, publish, share, approve,
    delete or change settings; a tool-inventory test enforces it. Sending a report (email, webhook, shared link) is a
    human-confirmed route; a scheduled report may be sent by a worker only if a person approved that schedule, the
    audience is frozen at approval (recipients can be removed at send time, never added), each recipient is marked
    `sending` before the provider call, and an `uncertain` delivery is never retried automatically. [ICS 11]

### White-label branding **[new]**

Neither sibling is white-label. This rule is the minimum for it; confirm it with the user and turn it into a test before
building features on top of it.

22. **Brand is data, not code.** No product or customer brand name, colour, font, logo, domain or legal text is
    hard-coded in code, prompts, templates or docs. The brand record (name, logo, palette, typography, domain, email
    sender, legal footer, locale, timezone) is stored as data and read through one tokens module that frontend theming
    (CSS variables), dashboard charts, emails, exports and prompts all use. Fix the missing-brand case with an explicit
    error, not a default brand (directive 16). [RA/ICS audit F-15: brand tokens duplicated in 12 files]

## Git, commits and PRs [RA 17, 21, 22]

- Commit messages, PR titles and descriptions and branch names are in English, in **Conventional Commits**
  (`<type>(<scope>): <lowercase imperative summary>`, no trailing period). Types: `feat`, `fix`, `refactor`, `chore`,
  `docs`, `test`, `perf`, `ci`.
- One commit, one reason to change; tests and docs travel with their code; do not mix types (a `refactor` changes no
  behaviour; security and bug fixes get their own `fix`); no hidden scope.
- PRs aim under 400 changed lines excluding tests, lockfiles and generated files; agree a split with the user before
  ~1,000. Every PR opens off `main`. Merge with a merge commit, never squash or rebase.
- Agents may commit without asking on a task branch, never on `main`, once a logical unit is complete and its targeted
  tests pass. Stage files by name (never `git add -A` or `git add .`) and read the staged diff first. Amend or squash
  only unpushed commits. Push and open PRs only when asked. Never merge, force-push or delete a branch without approval.
  End a task by reporting the commits made and anything left uncommitted.

## Verification commands (adjust to the final stack)

```bash
cd backend && python -m ruff check src cli tests
cd backend && python -m pytest tests/security tests/security_config -q
cd frontend && npx vitest run
```
