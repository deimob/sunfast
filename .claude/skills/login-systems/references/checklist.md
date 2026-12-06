# Pre-merge checklist: login / auth work

Tick every line or write why it does not apply in the PR description.

## Passwords
- [ ] bcrypt, 72-byte cap, hash never returned/logged; hash column deferred
- [ ] One password policy (min 10, max 72) used by change, create and reset
- [ ] Unknown email and wrong password: same status, same message, same timing path (dummy hash)
- [ ] Temp passwords generated with `secrets`, shown once, force `must_change_password`

## Sessions
- [ ] JWT carries `sub`, `iat`, `exp`, `jti`; algorithm pinned on decode; roles not in the token
- [ ] Production refuses to start with a missing/placeholder/short (<32) `JWT_SECRET_KEY`
- [ ] `purpose` tokens rejected as sessions (HTTP, WebSocket, `?token=`)
- [ ] Logout revokes `jti`; password change/reset invalidates older tokens via `password_changed_at`
- [ ] `change-password` returns a fresh token; frontend uses `fetchNewToken`
- [ ] Deactivation and role change end live sessions
- [ ] Session 401s carry `WWW-Authenticate: Bearer`; third-party 401s do not
- [ ] Redis fail-open vs fail-closed decision recorded

## Login abuse
- [ ] Per-email and per-IP counters with 15-min TTL; 429 after threshold; success clears the email counter
- [ ] IP from the proxy-set header, not client-controlled `X-Forwarded-For`
- [ ] Reverse proxy overwrites `X-Real-IP`

## Authorization
- [ ] Every new route has `get_current_user`/`require_admin`/`require_root` or a justified `PUBLIC_ROUTES` entry
- [ ] Object-level access helper used by every endpoint of the resource
- [ ] Root rules (single root, DB constraints, protections) intact; no self-lockout
- [ ] Public/candidate-facing app cannot import auth or receive the signing key
- [ ] No secrets in API responses (only `configured`/masked)

## RBAC (only if `references/rbac.md` is used)
- [ ] Every mutating route declares a permission (or is a justified self-service route); policy snapshot updated deliberately and reviewed
- [ ] Permissions and roles read from the DB per request, not from the token; role/permission change ends live sessions
- [ ] Grant ceiling, no self-edit, system roles read-only, role-in-use delete returns 409
- [ ] List, detail, bulk, search and export all use the same scope helper
- [ ] Frontend `useCan`/`PermissionRoute` only; backend and frontend permission lists match

## Transport and config
- [ ] CORS explicit origins, never `*`; docs disabled in production
- [ ] nginx security headers present at server level; HSTS only behind TLS
- [ ] `.env` not committed; every new variable added to `.env.example` and compose uses `${VAR?...}` for required ones
- [ ] Alembic: single head, guarded migration, seeder insert-only

## Frontend
- [ ] Token code only in `services/api.js`; guard test passes
- [ ] `fetchJson` is the only HTTP boundary; logout only on challenged 401
- [ ] `must_change_password` screen blocks everything else and does not open sockets
- [ ] Hooks are called before any early return in `LoginPage`
- [ ] `autoComplete` attributes correct; no `alert()/confirm()`; toasts with close button
- [ ] No unsanitised HTML sinks

## Verification
- [ ] `pytest tests/security tests/test_auth_hardening.py -q` green (Redis available so nothing silently skipped)
- [ ] `npx vitest run` green
- [ ] Manually: login, wrong password ×5 → 429, logout then reuse token → 401, reset password → forced change screen
- [ ] Docs updated if admin screens or login behaviour changed
- [ ] Commits atomic, Conventional Commits in English, no unrelated files staged
