# Backend patterns (FastAPI + SQLAlchemy + Redis)

Templates derived from `recruitment-agent/backend/src/core/auth.py`, `api/admin_auth.py`, `api/admin_users.py`,
`core/seed_admin.py`, `core/models.py::User`. User-facing strings are English here; use the project's language
(sibling: Mexican Spanish, "tú"). Keep stable machine codes (`account_disabled`) in English regardless.

Suggested layout (one concern per file):

```
src/core/env.py          is_production()
src/core/clock.py        utcnow()  (naive UTC; the only source of "now")
src/core/auth.py         hashing, JWT, revocation, dependencies
src/core/crypto.py       encrypt_secret / decrypt_secret (Fernet from ENCRYPTION_KEY only)
src/core/seed_admin.py   insert-only root seeder
src/api/auth.py          /auth/login /me /change-password /logout
src/api/users.py         /users admin CRUD + reset-password
src/schemas/auth.py      TokenResponse, UserResponse, ChangePasswordResponse, MessageResponse
src/services/redis_service.py   get_redis_client()
```

## 1. User model (+ Alembic migration)

```python
class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # At most one root; always an active admin. Only the startup seeder creates it.
        Index("uq_users_single_root", "is_root", unique=True, postgresql_where=text("is_root")),
        CheckConstraint("NOT is_root OR (is_admin AND is_active)", name="ck_users_root_is_active_admin"),
    )
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)       # stored lowercase
    password_hash = deferred(Column(String(255), nullable=False))              # never loaded by accident
    is_admin = Column(Boolean, default=False, nullable=False)
    is_root = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    must_change_password = Column(Boolean, default=False, nullable=False)
    # UTC; tokens issued before it stop working. NULL = never changed.
    password_changed_at = Column(DateTime, nullable=True)
    last_active_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
```

If you use separate DB roles (sibling: bot role vs panel role), grant the low-privilege role no `SELECT` on
`password_hash` (sibling `cli/db_grants.py`: `"users": ("password_hash", "odoo_api_key")`). Alembic migration: verify a
single head (`down_revision` = current head).

## 2. `core/auth.py`

```python
import calendar, logging, os, uuid
from datetime import timedelta, timezone
from typing import Optional

import bcrypt, jwt
from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from src.core.clock import utcnow
from src.core.database import get_db
from src.core.env import is_production
from src.core.models import User

logger = logging.getLogger(__name__)

_DEV_FALLBACK_KEY = "dev_insecure_secret_key"
_PLACEHOLDER_KEYS = {"change_this_to_a_secure_jwt_secret_in_production", _DEV_FALLBACK_KEY}
SECRET_KEY = os.environ.get("JWT_SECRET_KEY")
if is_production():
    if not SECRET_KEY:
        raise RuntimeError("JWT_SECRET_KEY is required in production.")
    if SECRET_KEY in _PLACEHOLDER_KEYS or len(SECRET_KEY) < 32:
        raise RuntimeError("Insecure JWT_SECRET_KEY in production: use a random value of at least 32 characters.")
elif not SECRET_KEY:
    logger.warning("No JWT_SECRET_KEY set! Using a static dev key. Never in production.")
    SECRET_KEY = _DEV_FALLBACK_KEY

ALGORITHM = "HS256"
try:
    ACCESS_TOKEN_EXPIRE_HOURS = float(os.environ.get("ACCESS_TOKEN_EXPIRE_HOURS", "12"))
except ValueError:
    ACCESS_TOKEN_EXPIRE_HOURS = 12.0

security_bearer = HTTPBearer(auto_error=False)

# Every 401 that means "your session is not valid" carries this header (RFC 9110). The frontend logs out only
# when it is present, so a 401 about another service's credentials never ends the session.
SESSION_CHALLENGE_HEADERS = {"WWW-Authenticate": "Bearer"}
ACCOUNT_DISABLED_CODE = "account_disabled"
_REVOKED_PREFIX = "revoked_jti:"


def session_unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers=SESSION_CHALLENGE_HEADERS)


# --- passwords -----------------------------------------------------------------------------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("utf-8"))
    except Exception:
        return False


# [improve] compare against this when the email is unknown so response time does not reveal accounts.
_DUMMY_HASH = hash_password("not-a-real-password")


def verify_password_or_dummy(plain: str, hashed: Optional[str]) -> bool:
    ok = verify_password(plain, hashed or _DUMMY_HASH)
    return ok if hashed else False


# --- tokens --------------------------------------------------------------------------------------
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    now = utcnow().replace(tzinfo=timezone.utc)
    expire = now + (expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS))
    payload = {**data, "exp": expire, "iat": now, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])  # always pin the algorithm list
    except jwt.ExpiredSignatureError:
        raise session_unauthorized("Your session has expired. Please sign in again.")
    except jwt.InvalidTokenError:
        raise session_unauthorized("Invalid access token.")


# --- revocation (Redis; fail-open, decision to confirm per project) -------------------------------
def revoke_token(payload: dict) -> None:
    jti, exp = payload.get("jti"), payload.get("exp")
    if not jti or not exp:
        return
    ttl = int(exp - utcnow().replace(tzinfo=timezone.utc).timestamp())
    if ttl <= 0:
        return
    try:
        from src.services.redis_service import get_redis_client
        get_redis_client().setex(f"{_REVOKED_PREFIX}{jti}", ttl, "1")
    except Exception as e:
        logger.warning("Could not revoke token (Redis unavailable): %s", type(e).__name__)


def is_token_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    try:
        from src.services.redis_service import get_redis_client
        return bool(get_redis_client().exists(f"{_REVOKED_PREFIX}{jti}"))
    except Exception as e:
        logger.warning("Could not check revocation (Redis unavailable): %s", type(e).__name__)
        return False


def token_predates_password_change(payload: dict, user: User) -> bool:
    """True when the token was issued before the user's last password change/reset (whole seconds)."""
    changed_at = user.password_changed_at
    if changed_at is None:
        return False
    iat = payload.get("iat")
    if iat is None:           # cannot prove it is newer
        return True
    return int(iat) < calendar.timegm(changed_at.timetuple())


# --- dependencies --------------------------------------------------------------------------------
def _user_from_token(token: Optional[str], db: Session, allow_password_change_pending: bool = False) -> User:
    if not token:
        raise session_unauthorized("Authentication required. Please sign in.")
    payload = decode_access_token(token)
    if payload.get("purpose") or is_token_revoked(payload.get("jti")):   # purpose tokens are not sessions
        raise session_unauthorized("Invalid access token.")
    user_id = payload.get("sub")
    if not user_id:
        raise session_unauthorized("Invalid access token.")
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise session_unauthorized("The user for this token no longer exists.")
    if not user.is_active:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": ACCOUNT_DISABLED_CODE, "message": "This account has been deactivated."},
        )
    if token_predates_password_change(payload, user):
        raise session_unauthorized("Your password changed. Please sign in again.")
    if user.must_change_password and not allow_password_change_pending:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You must change your temporary password first.")
    return user


def get_current_user(auth: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
                     db: Session = Depends(get_db)) -> User:
    return _user_from_token(auth.credentials if auth else None, db)


def get_current_user_allow_password_change(auth: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
                                           db: Session = Depends(get_db)) -> User:
    """Only for /me, /change-password and /logout."""
    return _user_from_token(auth.credentials if auth else None, db, allow_password_change_pending=True)


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not (current_user.is_admin or current_user.is_root):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Administrator permission required.")
    return current_user


def require_root(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_root:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only the root administrator can do this.")
    return current_user
```

If the same token must also authenticate a WebSocket (browsers cannot set headers), write one
`_authenticate_ws_token(token)` that applies the **same** checks: decode, reject `purpose`, revoked `jti`, missing
`exp`, unknown/inactive user, `must_change_password`, `token_predates_password_change`. Keep the role with the socket and
re-check the session periodically (sibling: every 60 s, closes with code 1008 after 3 failed checks in a row).

## 3. Auth router (`/auth`)

```python
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_FAILED_PER_EMAIL = 5
MAX_FAILED_PER_IP = 20


def _client_ip(request: Request) -> str:
    # The reverse proxy overwrites X-Real-IP with $remote_addr; the first X-Forwarded-For hop is client-controlled.
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    return real_ip or (request.client.host if request.client else "unknown")


def _rate_limit_keys(email: str, ip: str):
    return f"login_fail:email:{email}", f"login_fail:ip:{ip}"


def _check_login_rate_limit(email: str, ip: str) -> None:        # 429 when locked; fail-open if Redis is down
    try:
        r = get_redis_client()
        k_email, k_ip = _rate_limit_keys(email, ip)
        n_email, n_ip = int(r.get(k_email) or 0), int(r.get(k_ip) or 0)
    except Exception as e:
        logger.warning("Login rate limit skipped (Redis unavailable): %s", type(e).__name__)
        return
    if n_email >= MAX_FAILED_PER_EMAIL or n_ip >= MAX_FAILED_PER_IP:
        raise HTTPException(429, detail="Too many failed attempts. Try again in 15 minutes.")


def _register_failed_login(email: str, ip: str) -> None:
    try:
        r = get_redis_client()
        for key in _rate_limit_keys(email, ip):
            if r.incr(key) == 1:
                r.expire(key, LOGIN_WINDOW_SECONDS)
    except Exception as e:
        logger.warning("Could not register failed login: %s", type(e).__name__)


def _clear_failed_logins(email: str) -> None:
    try:
        get_redis_client().delete(_rate_limit_keys(email, "")[0])
    except Exception as e:
        logger.warning("Could not clear login counter: %s", type(e).__name__)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Email is required.")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=10, max_length=72)   # one policy everywhere


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    email, ip = payload.email, _client_ip(request)
    _check_login_rate_limit(email, ip)
    user = db.query(User).filter(User.email == email).first()

    if not verify_password_or_dummy(payload.password, user.password_hash if user else None):
        _register_failed_login(email, ip)
        raise HTTPException(401, detail="Incorrect email or password.")   # same message for both cases
    if not user.is_active:
        raise HTTPException(403, detail="This account has been deactivated.")

    _clear_failed_logins(email)
    if not user.must_change_password:
        user.last_active_at = utcnow()
        db.commit()
    return TokenResponse(access_token=create_access_token({"sub": str(user.id)}), user=_user_response(user))


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user_allow_password_change)):
    return _user_response(current_user)


@router.post("/change-password", response_model=ChangePasswordResponse)
def change_password(payload: ChangePasswordRequest, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user_allow_password_change)):
    user = current_user if object_session(current_user) is db else db.get(User, current_user.id)
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(400, detail="The current password is incorrect.")
    now = utcnow()
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.password_changed_at = now
    user.last_active_at = now
    db.commit()
    live_events.end_user_sessions(user.id)          # close sockets opened with old tokens, if you have any
    return ChangePasswordResponse(message="Password updated.",
                                  access_token=create_access_token({"sub": str(user.id)}))


@router.post("/logout", response_model=MessageResponse)
def logout(current_user: User = Depends(get_current_user_allow_password_change),
           auth=Depends(security_bearer)):
    try:
        payload = decode_access_token(auth.credentials)
        revoke_token(payload)
        live_events.end_token_session(payload.get("jti"))
    except HTTPException:
        pass
    return MessageResponse(message="Signed out.")
```

Notes
- Timing: a token minted in the same second as `password_changed_at` is accepted (`iat >= changed`); tests that expect
  rejection must sleep >1 s or backdate `password_changed_at` (the sibling tests do).
- `change_password` must `commit()` before issuing the new token.
- Social/OAuth sign-in: `state` is a short-lived (10 min) signed token with a `purpose` claim bound to the user;
  store the PKCE `code_verifier` in Redis keyed by the state `jti`; verify the ID token and `email_verified`; never
  accept the purpose token as a session.

## 4. User administration (`/users`)

Every mutating route depends on `require_admin`; list for non-admins returns a redacted directory.

```python
def generate_temp_password(length: int = 10) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(secrets.choice(chars) for _ in range(length))
```

Guards to keep (each has a test in `references/security-tests.md`):

```python
if target.is_root and not admin.is_root:                       raise 403   # only root touches root
if target.is_root and payload.email != target.email:           raise 400
if target.is_root and payload.is_admin is False:               raise 400
if target.is_root and payload.is_active is False:              raise 400
if admin.id == user_id and payload.is_active is False:         raise 400   # no self-lockout
if admin.id == user_id and payload.is_admin is False:          raise 400
# create: is_root=False always, email normalised + unique check, password policy shared with change-password
# delete: not root, not self, 409 if the user has history -> "deactivate instead"
# deactivate or role change -> live_events.end_user_sessions(user_id)
```

Reset password:

```python
temp = generate_temp_password(10)
target.password_hash = hash_password(temp)
target.must_change_password = True
target.password_changed_at = utcnow()      # kills every earlier token of the target
db.commit()
live_events.end_user_sessions(user_id)
return ResetPasswordResponse(message=..., temp_password=temp)   # shown once, never logged
```

## 5. Root seeder (insert-only)

```python
def seed_default_admin(db):
    root_email = os.environ.get("ROOT_EMAIL", "").strip().lower()
    root_password = os.environ.get("ROOT_PASSWORD", "").strip()
    root_name = os.environ.get("ROOT_NAME", "").strip()
    if db.query(User).filter(User.is_root.is_(True)).first():
        return                                              # never create a second root, never edit the first
    if not (root_email and root_password and root_name):
        logger.error("No root user and missing ROOT_EMAIL/ROOT_PASSWORD/ROOT_NAME; not created.")
        return
    if db.query(User).filter(User.email == root_email).first():
        logger.warning("User %s exists and is not root; seeder never promotes users.", root_email)
        return
    db.add(User(name=root_name, email=root_email, password_hash=hash_password(root_password),
                is_admin=True, is_root=True, is_active=True))
    db.commit()
```

`.env.example` documents `ROOT_*`, `JWT_SECRET_KEY`, `ENCRYPTION_KEY`, `ACCESS_TOKEN_EXPIRE_HOURS`, `ENVIRONMENT`,
`CORS_ALLOWED_ORIGINS`, `REDIS_URL`. Example values must look obviously fake and must be rejected by the production
check. A change to existing user rows is an Alembic migration with guards, never the seeder.

## 6. App wiring

```python
app = FastAPI(title="...", docs_url=None if is_production() else "/docs",
              redoc_url=None if is_production() else "/redoc",
              openapi_url=None if is_production() else "/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=_get_cors_origins(),   # explicit list, never "*"
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
```

`_get_cors_origins()`: `CORS_ALLOWED_ORIGINS` (comma list) → else `FRONTEND_URL` + `PUBLIC_URL` (+ `http://localhost:5173`
only when not production), de-duplicated, trailing slashes stripped.
