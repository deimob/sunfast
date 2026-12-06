# Security tests to ship with a login system

Modelled on `recruitment-agent/backend/tests/security/` (`test_route_inventory.py`, `test_auth_regressions.py`,
`test_password_session_rules.py`, `test_public_endpoints_locked.py`, `test_role_guard.py`) and
`tests/test_auth_hardening.py`. Rule: **never delete, skip or loosen a security test or allowlist to make it pass
without explicit user approval.** Tests that need Redis `pytest.skip` when it is unreachable (the feature is
fail-open there); CI must provide Redis so they run.

Run only these for auth work (plus the frontend guard):

```powershell
cd backend; python -m pytest tests/security tests/test_auth_hardening.py -q
cd admin-frontend; npx vitest run
```

## 1. Fixtures (shared)

```python
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_12345")   # before importing the app
client = TestClient(app)

@pytest.fixture
def make_user():
    created = []
    def _make(is_admin=False, must_change=False, changed_at=None, password="Passw0rd!xyz"):
        db = OwnerSession()                       # test fixtures may use the owner session to ARRANGE data only
        u = User(name="Auth Test", email=f"auth-{uuid.uuid4().hex}@example.com",
                 password_hash=hash_password(password), is_admin=is_admin, is_active=True,
                 must_change_password=must_change, password_changed_at=changed_at)
        db.add(u); db.commit(); db.refresh(u); created.append(u.id); db.close()
        return u
    yield _make
    db = OwnerSession(); db.query(User).filter(User.id.in_(created)).delete(synchronize_session=False)
    db.commit(); db.close()

def _bearer(user, **kwargs):
    return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)}, **kwargs)}"}
```

Use unique emails and a unique fake `X-Real-IP` per test so rate-limit counters never bleed between tests; clean
`login_fail:*` keys in `finally`.

## 2. Route inventory (the safety net)

Walk every route of every app, recursively through included routers/mounts, collect each route's dependency calls and
require one of `AUTH_DEPENDENCIES = {get_current_user, get_current_user_allow_password_change, get_current_user_bearer_or_query, require_admin, require_root, verify_webhook_token}`.

```python
PUBLIC_ROUTES = {   # (method, path) -> justification; keep MINIMAL
    ("GET", "/health"): "Liveness probe, static payload.",
    ("POST", "/api/auth/login"): "Credential login; protected by per-email/IP rate limiting.",
}
```

Tests:
- `test_inventory_is_not_empty` (sanity: the walk found routes)
- `test_every_route_is_protected_or_allowlisted`
- `test_public_routes_allowlist_has_no_stale_entries`
- `test_public_routes_have_justification` (`len(j.strip()) > 10`)
- `test_allowlisted_routes_that_are_actually_protected_are_removed`
- `test_no_unexpected_non_api_routes` (raw Starlette mounts bypass dependencies)
- `test_user_admin_mutations_require_admin` (all POST/PUT/PATCH/DELETE under `/users`, except a keep-alive `ping`)
- webhook routes depend on the shared-secret dependency
- if there is a public app/container: it serves **exactly** `PUBLIC_APP_ROUTES`, and a second test asserts it never imports `core.auth`

## 3. Auth regressions

| Test | Asserts |
|---|---|
| `test_garbage_and_missing_tokens_rejected` | no header / `Bearer nope` → 401 |
| `test_session_401s_carry_bearer_challenge` | missing, garbage, expired, purpose, deleted-user tokens → 401 **and** `WWW-Authenticate: Bearer` |
| `test_purpose_token_rejected_as_access_token` | token with `purpose` → 401 (HTTP, WebSocket and `?token=` routes) |
| `test_token_for_deleted_user_rejected` | `sub` of nonexistent user → 401 |
| `test_login_rate_limited_after_repeated_failures` | 5 × 401 then 429; correct password still 429 while locked |
| `test_login_same_message_for_unknown_email_and_wrong_password` | identical status and body |
| `test_logout_revokes_token` | `/me` 200 → logout 200 → `/me` 401 (needs Redis) |
| `test_cors_does_not_reflect_arbitrary_origin` | `Origin: https://evil.example` never echoed or `*` (GET and preflight) |
| `test_production_rejects_weak_or_missing_jwt_secret` | parametrize `"short"`, placeholder, dev fallback, `""`; run `python -c "import app"` in a **subprocess** with `ENVIRONMENT=production`; expect non-zero exit and `RuntimeError` |
| `test_production_disables_docs_with_strong_key` | `docs_url/redoc_url/openapi_url is None` |
| `test_is_production` | `ENVIRONMENT` or `APP_ENV` = `production`/`prod` (case-insensitive) |
| secrets never in responses | user list for a non-admin never contains another user's stored key; key endpoint returns `configured`, not the key |
| `test_secrets_use_only_encryption_key` | round-trip works with `ENCRYPTION_KEY`; a value encrypted with a JWT-derived key is unreadable; missing key → `RuntimeError` naming the variable |

Third-party credential failures: a mocked upstream 401 yields a structured `{code, message}` body and **no**
`WWW-Authenticate` header, and the panel session stays valid (`/me` → 200). Another user's stored credential is never
borrowed as a fallback.

## 4. Password and session rules

- Deactivated account → 403 with `detail == {"code": "account_disabled", "message": ...}`.
- `must_change_password`: protected route (e.g. `/users`) → 403; `/auth/me` and `/auth/logout` → 200.
- Change password unblocks and returns a working `access_token` (`/me.must_change_password` false, `/users` 200).
- Token issued before `password_changed_at` → 401 + challenge (set `password_changed_at = utcnow() + 10 s`).
- After `change-password` the old token dies and the returned one works.
- Admin `reset-password` ends the target's session (`time.sleep(1.1)` so the reset lands in a later second than `iat`).
- Token without `iat` is rejected once the password changed; users who never changed it keep sessions.

## 5. Endpoint-lock tests (`test_public_endpoints_locked.py` pattern)

- Every recruiter-facing endpoint → `401/403` unauthenticated (parametrize `(method, path, body)`).
- Removed/legacy endpoints → `404/405` (so they cannot silently return).
- WebSocket: refuses no token, garbage token, purpose token, revoked token; accepts a valid one.
- Webhooks: reject missing/wrong secret (header **and** query), and answer `503` in production when the secret is unset.

## 6. User-admin guards

One test each, via the HTTP API as the relevant actor:

- non-admin → 403 on create/update/delete/reset
- admin cannot modify/reset/delete root; root cannot be demoted, deactivated, renamed (email) or deleted
- admin cannot deactivate/demote/delete themselves
- creating a user can never set `is_root`
- a second root is impossible (DB unique partial index) and `is_root AND NOT is_admin` is impossible (CHECK)
- deleting a user with history → 409; deactivating revokes live sessions
- seeder: creates root once, never promotes/edits an existing user, logs when env vars are missing
- password policy: create-user, change-password and reset all accept/reject the same lengths

## 7. DB-role guard (if you use separate DB roles)

- The low-privilege role cannot `SELECT password_hash` (assert `permission denied` on that column).
- Application code runs under its production role in tests (`panel_db` / `bot_db` fixtures); the owner/superuser session
  only arranges data. A conftest guard fails any test whose app code runs as owner or is refused a statement, even if the
  code swallows the exception.

## 8. CI job (`.github/workflows/security-tests.yml`)

On `pull_request` and push to `main`, `permissions: contents: read`, `concurrency` cancelling stale runs:

- **backend**: ubuntu, Postgres + Redis service containers, create restricted roles, dummy env values (`JWT_SECRET_KEY` ≥ 32
  chars, `ENCRYPTION_KEY`, `ROOT_*`, `ENVIRONMENT: development`), `pip install -r requirements-dev.txt`,
  `python -m pytest tests/security tests/security_config tests/test_auth_hardening.py … -q`.
- **frontend**: Node 18, `npm ci`, `npx vitest run`.
- `tests/security_config`: dependency pins and deploy config (compose binds ports to localhost, no `env_file` leaking
  `JWT_SECRET_KEY` into the public container, nginx headers present).
