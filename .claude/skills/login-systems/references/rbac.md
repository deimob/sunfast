# RBAC: roles, permissions, scopes

**Status: proposal.** recruitment-agent does not implement this. It has three tiers as boolean columns
(`is_root`, `is_admin`, everyone else) and object-level scoping through an assignment table. This file keeps what works
there and adds named permissions so the model survives a fourth and fifth role. If the project's own `AGENTS.md`
defines a model, that wins; replace the "Model" section and keep the rest.

Use this file when the project needs more than "admin vs. everyone". For two tiers, the dependencies in
`backend-patterns.md` §2 (`require_admin`, `require_root`) are enough, so don't build this.

## 1. Model

Three separate questions, three separate mechanisms. Do not merge them.

| Question | Mechanism | Example |
|---|---|---|
| What *kind* of action may this user perform? | **Permission** (named string), granted through a **role** | `users:write` |
| On *which records* may they perform it? | **Scope** (assignment table + one helper per resource) | recruiter sees only assigned vacancies |
| Who may change the above? | **Escalation guards** | cannot grant a permission you don't hold |

Rules:
- **Deny by default.** A route with no declared permission fails the route-inventory test (§6).
- **Permissions are code-bound.** The catalogue is a constant in code (`PERMISSIONS`), because routes reference it. It is
  never created or edited through the API (sibling directive 13: code-bound catalogues change only with a migration
  alongside the code).
- **Roles are data.** System roles are seeded insert-only; their permission sets change only through an Alembic
  migration with guards. Custom roles (optional) are created in the admin UI from the existing catalogue.
- **Roles and permissions are read from the database on every request, never from the token** (sibling rule for
  roles, `backend-patterns.md` §2). A role change takes effect on the next request, and live sockets close (§4).
- **`root` stays a special case**: the single user flagged `is_root`, implicitly holding every permission, protected by the
  DB constraints already in `backend-patterns.md` §1. It is not a role.
- **One role per user** (`role_id NOT NULL`), by decision. Do not add a `user_roles` join table or "extra permissions"
  per user: they multiply the escalation guards and the test matrix. When someone needs a mix, create a role for it.
- Name permissions `resource:action`. Actions: `read`, `write`, `delete`, `manage` (for settings/administration). No
  wildcards (`*`, `users:*`) in grants.

## 2. Schema

```python
# core/permissions.py: the catalogue. Single source of truth; routes import from here.
from typing import Final

USERS_READ: Final = "users:read"          # full directory with admin metadata
USERS_WRITE: Final = "users:write"        # create, edit, deactivate
USERS_RESET_PASSWORD: Final = "users:reset_password"
ROLES_MANAGE: Final = "roles:manage"
CANDIDATES_READ_ALL: Final = "candidates:read_all"
CANDIDATES_READ_ASSIGNED: Final = "candidates:read_assigned"
CANDIDATES_WRITE: Final = "candidates:write"
SETTINGS_MANAGE: Final = "settings:manage"
# ...one constant per permission the project's routes need

PERMISSIONS: Final[frozenset[str]] = frozenset(
    v for k, v in globals().items() if k.isupper() and isinstance(v, str) and ":" in v
)

# System roles: seeded insert-only; permission changes go in a migration.
SYSTEM_ROLES: Final[dict[str, frozenset[str]]] = {
    "admin": frozenset(PERMISSIONS),
    "recruiter": frozenset({CANDIDATES_READ_ASSIGNED, CANDIDATES_WRITE}),
}
```

```python
class Role(Base):
    __tablename__ = "roles"
    id = Column(Integer, primary_key=True)
    name = Column(String(64), unique=True, nullable=False)
    description = Column(String(255), nullable=False)
    is_system = Column(Boolean, nullable=False, default=False)   # system roles are read-only through the API

class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id = Column(Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission = Column(String(64), primary_key=True)             # validated against PERMISSIONS in code

class User(Base):
    # ...columns from backend-patterns.md §1...
    role_id = Column(Integer, ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False)   # RESTRICT: a role in use cannot be deleted
    role = relationship("Role", lazy="joined")
```

Migration notes:
- Do **not** add `server_default` for `role_id`. Backfill existing users explicitly (`is_admin` → `admin`, others → the
  least-privileged role), with a guard that aborts if a user matches neither, then set `NOT NULL`, then drop `is_admin`.
  New projects never create `is_admin`.
- Add a test that every `role_permissions.permission` of a system role is in `PERMISSIONS`, and that
  `SYSTEM_ROLES` in code equals the rows after migrations (catches a permission added in code but not granted).
- The low-privilege DB role (if you use one) needs `SELECT` on `roles`/`role_permissions` but no write access.

## 3. Enforcement

```python
# core/auth.py (extends backend-patterns.md §2)
from fastapi import Depends, HTTPException, status

def permissions_of(user: User) -> frozenset[str]:
    if user.is_root:
        return PERMISSIONS
    # user.role is joined-loaded; role_permissions loaded once per request (selectin) and not cached across requests.
    return frozenset(rp.permission for rp in user.role.permissions)


def require_permission(*required: str):
    """Dependency factory. Deny by default: unknown permission names fail at import time, not at request time."""
    unknown = set(required) - PERMISSIONS
    if not required or unknown:
        raise RuntimeError(f"require_permission: unknown or empty permission set {sorted(unknown) or required}")

    def dependency(current_user: User = Depends(get_current_user)) -> User:
        if not set(required) <= permissions_of(current_user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You do not have permission to do this.")
        return current_user

    dependency.required_permissions = frozenset(required)   # read by the route-inventory / policy tests
    return dependency
```

Usage: `current_user: User = Depends(require_permission(USERS_WRITE))`. Keep `require_root` for the few root-only
actions (they are not a permission). `require_admin` becomes a thin alias for a role-free check only if the project
still has callers; prefer removing it.

Rules:
- The 403 message never names the missing permission (it leaks the model). Log it server-side instead.
- 401 vs 403 stays as in the auth core: no session → 401 with the challenge; session ok but not allowed → 403 without it.
- A deactivated user, a pending forced password change, and a revoked token are rejected *before* permissions are read
  (they happen inside `get_current_user`).
- `get_current_user_allow_password_change` routes (`/me`, `/change-password`, `/logout`) need no permission.
- If a WebSocket carries role-dependent data, keep the permission set (or role id) with the socket, re-check it in the
  periodic session check, and close with 1008 when it changed (sibling `_session_still_valid` compares role flags).

## 4. Role changes take effect immediately

- Changing a user's role, changing a role's permissions, or deactivating a user calls
  `live_events.end_user_sessions(user_id)` for every affected user (for a role edit: every user holding that role).
- HTTP needs nothing more because permissions are read per request. Do not cache permissions in Redis across requests;
  if profiling forces a cache, invalidate it in the same transaction path that edits roles and test the invalidation.
- Every role/permission/assignment change writes an audit event (who, target, before, after). The sibling's
  `activity_log_service` is the model.

## 5. Scope (which records)

A permission says *may read candidates*; scope says *which ones*. Express the difference in the catalogue
(`candidates:read_all` vs. `candidates:read_assigned`) and implement it in **one helper per resource**, used by every
endpoint of that resource, list and detail alike.

```python
def allowed_vacancy_ids(user: User, db: Session) -> set[int] | None:
    """None = unrestricted (read_all). Otherwise the ids the user is assigned to."""
    if CANDIDATES_READ_ALL in permissions_of(user):
        return None
    if CANDIDATES_READ_ASSIGNED not in permissions_of(user):
        return set()
    return {vid for (vid,) in db.query(UserVacancy.vacancy_id).filter(UserVacancy.user_id == user.id)}


def check_candidate_access(user: User, candidate: Candidate, db: Session) -> None:
    allowed = allowed_vacancy_ids(user, db)
    if allowed is None:
        return
    if not ({a.vacancy_id for a in candidate.applications} & allowed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You do not have access to this candidate.")
```

- The list query filters with the same `allowed_vacancy_ids`; never re-implement the rule in the query. Divergence between
  list and detail was the source of the sibling's access leaks (commit `9749c548`).
- Bulk endpoints (ids in the body) check **every** id and fail the whole request if one is not allowed.
- Choose 403 or 404 for out-of-scope records per project and keep it uniform; 404 hides existence, 403 matches the sibling.
- Include the scope in live-event audiences so sockets never receive records the user could not fetch (sibling
  `live_events.Audience`).
- Search, exports, counts, dashboards and "recent activity" are list endpoints too; scope them.

## 6. Policy as a test

A route's access must be reviewable in a diff. Extend the route-inventory test:

```python
def _declared_permissions(route) -> frozenset[str]:
    return frozenset().union(*(getattr(c, "required_permissions", frozenset()) for c in _collect_calls(route.dependant)))

def _is_protected(route) -> bool:       # replaces the AUTH_DEPENDENCIES-only check
    calls = _collect_calls(route.dependant)
    return bool(calls & AUTH_DEPENDENCIES) or any(hasattr(c, "required_permissions") for c in calls)
```

Tests to ship:

| Test | Asserts |
|---|---|
| `test_every_mutating_route_declares_a_permission_or_is_allowlisted` | every POST/PUT/PATCH/DELETE declares `require_permission(...)`, `require_root`, or sits in `SELF_SERVICE_ROUTES` with a justification (`/auth/change-password`, `/users/ping`) |
| `test_policy_snapshot_matches` | `{(method, path): sorted(permissions)}` equals a committed `tests/security/policy_snapshot.json`; any access change is a visible diff and needs a reviewer. Updating the snapshot is a deliberate step, never auto-generated in CI |
| `test_all_declared_permissions_exist` | every declared permission is in `PERMISSIONS`; every `PERMISSIONS` entry is used by at least one route (no dead grants) |
| `test_system_roles_match_catalogue` | code `SYSTEM_ROLES` equals migrated rows; no role holds an unknown permission |
| `test_role_matrix` | parametrize `(role, method, path)` from the snapshot; with a user of each system role assert 2xx/4xx other than 403 when granted and exactly 403 when not |
| `test_permission_change_is_immediate` | grant → request succeeds; revoke → the very next request is 403, no new login |
| `test_role_change_closes_live_sockets` | socket open → change role → socket closed with 1008 |
| scope tests | recruiter reads an assigned record, gets 403/404 on another's; list never contains out-of-scope ids; bulk with one foreign id is rejected whole |

## 7. Administration guards (escalation)

Extends "User administration" in `SKILL.md`. Each guard has a test.

- **Grant ceiling.** A caller may assign only roles whose permissions are a subset of their own (root: any). Applies to
  create-user, update-user and role-edit.
- **No self-edit of role or permissions**, and no editing a role that has permissions the caller lacks.
- **System roles are read-only through the API** (`is_system`); only migrations change them. Custom roles: editable by
  holders of `roles:manage` within the grant ceiling.
- **A role in use cannot be deleted** (FK `RESTRICT`); surface it as a 409 listing the count of users, not a 500.
- **Last-privileged-user guard.** There is always at least one active user able to manage users and roles. Root satisfies
  this by construction (the DB forbids deactivating or deleting it); keep the check if the project ever drops root.
- **Root remains untouchable** by anyone else (existing rules).
- `permission` strings arriving in a request are validated against `PERMISSIONS`; unknown → 422.

## 8. Frontend

Permissions are UX only. The API enforces everything.

- `/auth/me` returns `role` (name) and `permissions: string[]` (root: the full catalogue). Store them with the user object
  in the session helper, and refresh on `user-updated` and on every `ProtectedRoute` load.
- One hook and one component, nothing else reads role names or `is_admin`:

```jsx
export const useCan = (...perms) => {
  const user = getCurrentUserStored();
  const granted = new Set(user?.permissions ?? []);
  return perms.every((p) => granted.has(p));
};

export function Can({ permission, children, fallback = null }) {
  return useCan(permission) ? children : fallback;
}

export default function PermissionRoute({ permission }) {      // replaces AdminRoute
  return useCan(permission) ? <Outlet /> : <Navigate to="/admin/dashboard" replace />;
}
```

- Hide or disable controls with `<Can>`; never rely on it. A forbidden action still shows the server's 403 as a toast.
- A 403 without the `account_disabled` code never ends the session.
- The permission names are duplicated on the frontend (`permissions.js`). Add a test that fails when the frontend list
  differs from the backend catalogue (generate it from `/openapi` or a checked-in JSON both sides test against).
- A role/permission admin screen lists roles and their permissions read-only for system roles, with the grant ceiling
  reflected (controls the caller cannot use are disabled, with a tooltip explaining why).

## 9. Migrating from boolean flags (`is_admin`)

1. Add `roles`, `role_permissions`, seed system roles (insert-only), add `users.role_id` nullable.
2. Backfill in an Alembic migration with guards: `is_admin` → `admin`, others → `recruiter`; abort if a count does not
   match what the migration expects.
3. Switch routes from `require_admin` to `require_permission(...)` one router per PR (atomic commits; a split never
   changes behaviour in the same PR). Keep the policy snapshot green after each.
4. Make `role_id NOT NULL`, stop reading `is_admin`, then drop it in a later migration.
5. Replace `AdminRoute` with `PermissionRoute` and remove `is_admin` from the frontend and `/auth/me`.

## 10. What not to do

- Do not put role names or permissions in the JWT.
- Do not check `user.role.name == "admin"` anywhere in route code; check permissions.
- Do not create permissions at runtime or through the API.
- Do not give a permission a meaning that depends on the caller's role (`users:write` means the same for everyone;
  differences between roles are *which* permissions they hold).
- Do not rely on the frontend hiding a button.
- Do not widen a scope in a query "just for this screen"; add a permission and a test.
- Do not loosen or regenerate the policy snapshot to make a failing test pass without explicit approval.
