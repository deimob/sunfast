---
name: login-systems
description: Build or modify a login / authentication system (credential login, JWT sessions, logout and revocation, forced password change, admin password reset, roles, route protection, login rate limiting, frontend session handling) following the practices of the recruitment-agent project. Use when the user asks to add login, auth, sessions, password change/reset, user management, role checks, protected routes or auth tests to a FastAPI + React project (or an equivalent stack).
---

# Login systems

Distilled from `recruitment-agent` (`AGENTS.md` directives 11, 17, 19, 20, 24; `backend/src/core/auth.py`;
`backend/src/api/admin_auth.py`; `backend/src/api/admin_users.py`; `backend/tests/security/*`;
`admin-frontend/src/services/api.js`, `ProtectedRoute.jsx`, `LoginPage.jsx`). The reference stack is
FastAPI + SQLAlchemy + Alembic + Redis + React/Vite. On another stack keep the **behaviours** in this file and
translate the code.

Two kinds of rule appear below. **[sibling]** = what recruitment-agent actually does. **[improve]** = a gap found
while reading it, fixed here on purpose (see "Known gaps in the sibling").

## 0. Before writing code

### 0.1 Read the repo, then ask only what it cannot answer

1. Read the target project's `AGENTS.md` / `CLAUDE.md` first; its directives beat this file. Also look at what already
   exists (stack, existing `users` table, auth code, frontend, Redis, test setup). Do not ask what the repo answers.
2. Ask the user **in one message, at most three questions**, each with a recommended default, and only for what is
   still unknown:
   - **Stack**: backend/frontend/database/Redis (default: FastAPI + SQLAlchemy + Alembic + Redis, React/Vite).
   - **Session transport**: Bearer header as in the sibling (default: the templates cover it fully), or HttpOnly cookie
     (stronger against XSS, but needs CSRF protection and is an L5 item with only notes in `frontend-patterns.md` §7; see §3).
   - **User-facing language** of messages and UI (no default: ask; the sibling's Mexican Spanish is project-specific).
   Everything else (who logs in, token lifetime, Redis fail-open) takes the default in §1 and goes in the PR/plan as one line each.
3. This is a security-critical area. Follow `references/checklist.md` before calling the work done.

### 0.2 Scope ladder: build only the levels requested

Each level builds on the previous one. Read only the references a level needs.

| Level | Builds | Read |
|---|---|---|
| **L1 Core login** | `users` table (+ `is_root` and its DB constraints if L3/L4 are likely, they are hard to retrofit), `core/auth.py`, `/auth/login` `/me` `/logout`, bcrypt, JWT with `jti`, jti revocation, login rate limit, insert-only first-user seeder from env, route protection + route-inventory test, frontend `api.js`/`fetchJson`/`LoginPage`/`ProtectedRoute` | `backend-patterns.md` §1-3, §5-6, `frontend-patterns.md` §1-3, §6, `security-tests.md` §1-3, §5, §8 |
| **L2 Account lifecycle** | `password_changed_at`, `must_change_password`, `/auth/change-password` returning a fresh token, `get_current_user_allow_password_change`, `fetchNewToken`, `ChangePasswordForm`, forced-change screen | `backend-patterns.md` §2-3, `frontend-patterns.md` §1, §5, `security-tests.md` §4 |
| **L3 User administration** | `/users` CRUD, admin reset-password, root protections and self-lockout guards, `is_admin` flag. **If L4 is planned, skip `is_admin` and go straight to roles** | `backend-patterns.md` §4, `security-tests.md` §6 |
| **L4 RBAC** | One role per user, named permissions, scopes, escalation guards, policy snapshot | `rbac.md` (replaces `is_admin` and `AdminRoute`) |
| **L5 Extras** | OAuth sign-in, WebSocket auth, `?token=` download tokens, DB-role separation, cookie sessions | the relevant notes in `backend-patterns.md` §2-3, `frontend-patterns.md` §7, `security-tests.md` §7 |

How to choose and proceed:
- **The user named the scope** ("with roles", "just login", "admin screens too"): build exactly that, up to the named
  level, without re-asking.
- **The prompt is vague** ("add login"): build **L1 and L2**, then stop.
- **Never build beyond the requested level**, and never open the references of a level that is out of scope.
- **After each level**, run that level's tests, then report in a few lines: what exists, what was verified, what was
  deliberately not built. When the scope was inferred (vague prompt), ask before starting the next level; when the user
  named the scope, continue to the named level and stop there.
- Anything the user asks later (for example "now add roles") is the next level; do not rebuild earlier ones, and read
  the existing code before extending it.

## 1. Non-negotiable behaviours

**Passwords**
- Hash with `bcrypt` (direct, not passlib). bcrypt truncates at 72 bytes, so cap new passwords at 72 and hash `[:72]`. **[sibling]**
- Never store, log, return or echo a password or hash. Make the hash column `deferred`, and give low-privilege DB roles no `SELECT` on it. **[sibling]**
- New passwords: min 10, max 72, **one rule everywhere** (login change, admin create, reset). **[improve]** The sibling's admin "create user" allows 6.
- Login request: `email` trimmed + lowercased, `password` 1..128 chars. Emails are always normalised the same way at write and read.

**Login endpoint (`POST /auth/login`)**
- Order: rate-limit check → load user → verify password → check `is_active` → clear counter → issue token. **[sibling]**
- Wrong email and wrong password return the **same** 401 message and both count as a failed attempt. **[sibling]**
- Run a bcrypt compare against a dummy hash when the user does not exist, so timing does not reveal registered emails. **[improve]**
- Rate limit in Redis: 5 failures per email and 20 per IP per 15 min → `429`. Success clears the email counter. A correct password during lockout is still refused. **[sibling]**
- Client IP comes from `X-Real-IP` set by the reverse proxy (`$remote_addr`), never from the client-controlled first hop of `X-Forwarded-For`. **[sibling]**
- Deactivated account → `403` with `detail = {"code": "account_disabled", "message": ...}`, only after the password was verified. **[sibling]**

**Tokens / sessions**
- JWT HS256 with `sub`, `iat`, `exp`, `jti` (uuid4 hex). Expiry from `ACCESS_TOKEN_EXPIRE_HOURS` (sibling default 12; prefer shorter for new projects). Roles are **not** in the token: load the user on every request. **[sibling]**
- Secret rules at import time: in production, missing, placeholder, or `< 32` chars → `RuntimeError` (app refuses to start). Dev gets a loud-warning fallback. Production is detected by `ENVIRONMENT` or `APP_ENV` in `production|prod`. **[sibling]**
- Purpose-bound tokens (OAuth state, email links) carry a `purpose` claim and must **never** be accepted as access tokens (HTTP and WebSocket). **[sibling]**
- Logout revokes the `jti` in Redis until `exp` (`SETEX revoked_jti:<jti> <ttl>`), and closes live sockets of that token. **[sibling]**
- A password change or admin reset sets `password_changed_at = utcnow()`; any token whose `iat` is older is rejected (compare whole seconds; a token without `iat` is rejected once a change exists). **[sibling]**
- `change-password` returns a **fresh access token** so the current session survives while all others die. **[sibling]**
- Redis down: revocation and rate limit **fail open with a warning log** in the sibling. Keep that only if availability beats lockout protection for the project; say so explicitly in the PR. **[sibling, decision to confirm]**

**Every 401 about the session carries `WWW-Authenticate: Bearer`.** A 401 that is about a *third-party* credential (Odoo key, Google token) must **not** carry it, and uses a structured `{code, message}` body. The frontend logs out only on the header. **[sibling]**

**Authorization**
- Every route depends on `get_current_user` or `require_admin` (or `require_root`), unless listed in a `PUBLIC_ROUTES` allowlist with a justification, enforced by a route-inventory test. Webhooks use a shared-secret dependency. **[sibling]**
- Dependency family (one `_user_from_token` core):
  - `get_current_user` → refuses `must_change_password` with 403.
  - `get_current_user_allow_password_change` → only for `/me`, `/change-password`, `/logout`.
  - `get_current_user_bearer_or_query` → `?token=` only for `<img>/<iframe>` sources that cannot send headers. Avoid for new code; prefer short-lived, purpose-bound download tokens. **[improve]**
  - `require_admin`, `require_root`.
- Object-level checks (a recruiter sees only their vacancies/candidates) live in a named helper (`_check_candidate_access`) and every endpoint of that resource calls it. Admin/root bypass inside the helper, not at call sites.
- More than two privilege tiers, or permissions that do not follow the tiers? Use named permissions, roles and scoped access from `references/rbac.md` (proposal, not a sibling practice) instead of adding more boolean flags. For admin vs. everyone, the dependencies above are enough.
- Admin screens/routes are split by privilege in a separate router/app from public ones; the public container never imports `core.auth` and never receives `JWT_SECRET_KEY`. **[sibling]**

**User administration**
- At most one `root`, created only by the startup seeder from `ROOT_EMAIL/ROOT_PASSWORD/ROOT_NAME`; DB enforces it (`unique partial index on is_root` + `CHECK (NOT is_root OR (is_admin AND is_active))`). API cannot create, demote, deactivate, delete, rename, or reset the root unless the caller *is* the root. **[sibling]**
- Admin cannot deactivate, demote or delete themselves.
- Admin reset: generate a 10+ char temp password with `secrets.choice`, set `must_change_password=True` and `password_changed_at=now`, end the target's live sessions, return the temp password **once**.
- Users with history are deactivated, not deleted (audit trail). Deactivating or changing role ends their live sessions.
- Seeders are **insert-only**: never promote, rename or edit an existing user. **[sibling]**

**Secrets at rest** (API keys, OAuth refresh tokens): Fernet key derived only from `ENCRYPTION_KEY`, never from `JWT_SECRET_KEY` (components that decrypt must not hold the signing key). API responses return `configured` / masked values only. **[sibling]**

**Transport / config**
- CORS: explicit origin list from `CORS_ALLOWED_ORIGINS` (fallback `FRONTEND_URL`/`PUBLIC_URL`; localhost only outside production). Never `*` with credentials.
- Disable `/docs`, `/redoc`, `/openapi.json` in production.
- nginx adds `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, CSP, HSTS (in the server block, not in `location`s) and overwrites `X-Real-IP`.
- Never commit `.env`; add every new required variable to `.env.example`; no insecure defaults in code for secrets (`${VAR?...}` in compose).

## 2. Workflow (applies within each level of §0.2; skip the steps a level does not need)

1. **Models + migration**: `users` table (see `references/backend-patterns.md` §1). Alembic migration with a single head; no `server_default` hacks for business values.
2. **Core auth module** (`core/auth.py`) from the template. One file, one concern; it must not import routers.
3. **Auth router** (`/auth`: login, me, change-password, logout) + schemas (`TokenResponse`, `UserResponse`, `ChangePasswordResponse` with `access_token`).
4. **User admin router** (`/users`) with the protections in §1.
5. **Wire protection**: every other router gets the dependency; add the route-inventory test *before* adding more routes.
6. **Frontend**: `api.js` session helpers + `fetchJson`, `LoginPage`, `ProtectedRoute`, `AdminRoute`, `ChangePasswordForm` (see `references/frontend-patterns.md`).
7. **Tests**: copy the matrix in `references/security-tests.md`; run the security suite, not the whole suite.
8. **Docs**: update the project's user/admin guide if login behaviour or admin screens changed (sibling directive 5).

## 3. Frontend rules (React)

- One HTTP boundary `fetchJson`. It attaches `Authorization: Bearer`, logs out **only** on `401 + WWW-Authenticate: Bearer`, converts HTML error pages (proxy 502/504) into a clean message, and exposes `error.status` / `error.code`.
- Token storage lives only in `services/api.js` (a guard test fails if any other file does `localStorage.setItem` with a token-like name). **[improve]** The sibling uses `localStorage`, which any XSS can read; for a new project prefer an HttpOnly + Secure + SameSite cookie and CSRF protection, and say which was chosen.
- Never `alert()`/`confirm()`; feedback via `toast` (sonner, `closeButton`). No `dangerouslySetInnerHTML`/`innerHTML`/`document.write` without the sanitizer.
- `ProtectedRoute`: no token → `<Navigate to="/admin/login" state={{from}}/>`; `must_change_password` → render **only** the change-password screen and do not open sockets; refresh `/auth/me` on load.
- `AdminRoute` is UX only; the API enforces the role.
- Password fields: `autoComplete="current-password"` / `"new-password"`, a hidden/readonly `username` field in the change form, show/hide toggle, `maxLength={72}` on new passwords, client min length mirrors the server.
- A request that replaces the token (change password) uses `fetchNewToken` with a cross-tab "renewal pending" mark so a 401 for the old token does not log the new session out.
- Login form: call hooks before any early `return <Navigate/>` **[improve]** (the sibling's `LoginPage` returns before `useState`, which breaks the Rules of Hooks).

## 4. Conventions inherited from the sibling

- Conventional Commits in English, one logical change per commit, tests/docs with their code; never `git add -A`; never commit on `main`; push/PR only when asked (directives 17, 21, 22).
- Backend time only via a `clock.utcnow()` helper (naive UTC); no `datetime.now()`.
- Translate third-party errors at **one** boundary helper; never put raw exceptions or upstream bodies in `HTTPException.detail` (directive 20).
- Files/functions stay small (400/600 lines, 80/120 for functions). Auth core, auth router and user-admin router are separate files.
- User-facing text language is a project decision (sibling: Mexican Spanish, "tú"); ask or read the project's directive, don't assume.
- Run only targeted tests, except that touching auth/routes/roles/uploads/webhooks requires the full security suite.

## 5. Known gaps in the sibling (do not copy blindly)

| Gap | Where | What this skill does instead |
|---|---|---|
| Token in `localStorage` | `api.js` | Prefer HttpOnly cookie; if Bearer, keep it isolated + guarded |
| No dummy-hash compare for unknown email | `login()` | Constant-time-ish path |
| Admin-created passwords min 6 vs 10 on change | `CreateUserRequest` | One policy |
| `?token=` in URL for downloads | `get_current_user_bearer_or_query` | Short-lived purpose-bound token |
| Rate limit/revocation fail-open | Redis helpers | Explicit decision recorded in PR |
| Hooks after early return | `LoginPage.jsx` | Hooks first |
| Temp password alphabet is letters+digits only, 10 chars | `generate_temp_password` | Fine given forced change; keep `secrets` |
| No password-complexity/breach check | — | Optional: length + common-password denylist |

## 6. References

- `references/backend-patterns.md` — user model, `core/auth.py`, login/logout/change-password, rate limit, user admin guards, startup/seeder.
- `references/frontend-patterns.md` — `api.js`, `fetchJson`, `ProtectedRoute`, `AdminRoute`, `ChangePasswordForm`, `LoginPage`.
- `references/rbac.md` — roles, named permissions, record scopes, escalation guards, policy-snapshot tests, migration from `is_admin` (read only when the project needs more than admin vs. everyone).
- `references/security-tests.md` — route inventory, auth regressions, session/password tests, frontend guard test, CI job.
- `references/checklist.md` — pre-merge checklist.
