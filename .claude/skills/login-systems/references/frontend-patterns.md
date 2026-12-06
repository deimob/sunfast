# Frontend patterns (React 18 + Vite + React Router + sonner)

Derived from `admin-frontend/src/services/api.js`, `pages/LoginPage.jsx`, `components/common/ProtectedRoute.jsx`,
`AdminRoute.jsx`, `ChangePasswordForm.jsx`, `security.guard.test.js`. Text is shown in English; use the project's UI
language. Follow the project's own UI style guide and shared form components (sibling: `TextInput`, `FormField`,
`Button`; never hand-built inputs).

## 1. `services/api.js` (the only file that touches the token)

```js
export const API_BASE = '/api/admin';
const TOKEN_KEY = 'app_token';
const USER_KEY = 'app_user';

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export function setToken(token) {
  token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY);
}
export function getCurrentUserStored() {
  try { const s = localStorage.getItem(USER_KEY); return s ? JSON.parse(s) : null; } catch { return null; }
}
export function setCurrentUserStored(user) {
  user ? localStorage.setItem(USER_KEY, JSON.stringify(user)) : localStorage.removeItem(USER_KEY);
}

// Only a 401 with the session challenge means the panel session is gone.
export function isSessionRejected(res) {
  if (res.status !== 401) return false;
  const challenge = res.headers.get('WWW-Authenticate');
  return challenge !== null && /^\s*bearer\b/i.test(challenge);
}

export function endSession(requestUrl = '') {
  setToken(null); setCurrentUserStored(null);
  const isLoginUrl = requestUrl.includes('/auth/login') || window.location.pathname.includes('/admin/login');
  if (!isLoginUrl) window.location.href = '/admin/login';
}

/** Revokes the token server-side and forgets the session even if the server refuses. */
export async function logout() {
  try { await fetchJson(`${API_BASE}/auth/logout`, { method: 'POST' }); }
  catch (_) { /* already expired/revoked */ }
  finally { setToken(null); setCurrentUserStored(null); }
}
```

**Token renewal across tabs** (change-password ends the old token before the response delivers the new one):

```js
const RENEWAL_KEY = 'app_token_renewal';
const RENEWAL_TIMEOUT_MS = 30000;
const RENEWAL_POLL_MS = 250;
const tokenRenewalPending = () => {
  const since = Number(localStorage.getItem(RENEWAL_KEY));
  return since > 0 && Date.now() - since < RENEWAL_TIMEOUT_MS;       // expires so a closed tab cannot block others
};
async function tokenRenewalSettled() {
  while (tokenRenewalPending()) await new Promise((r) => setTimeout(r, RENEWAL_POLL_MS));
}

export async function fetchNewToken(url, options = {}) {
  localStorage.setItem(RENEWAL_KEY, String(Date.now()));
  try {
    const response = await fetchJson(url, { ...options, replacesToken: true });
    setToken(response.access_token);
    return response;
  } finally { localStorage.removeItem(RENEWAL_KEY); }
}
```

**`fetchJson`: the single HTTP boundary**

```js
export async function fetchJson(url, options = {}) {
  const token = getToken();
  const headers = { ...(!options.isFormData ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const fetchOptions = { ...options, headers };
  delete fetchOptions.isFormData; delete fetchOptions.replacesToken;

  const res = await fetch(url, fetchOptions);

  if (isSessionRejected(res)) {
    let errorText = '401 Unauthorized';
    try { errorText = await res.text(); } catch {}
    if (!options.replacesToken) await tokenRenewalSettled();
    const stored = getToken();
    if (!stored || stored === token) endSession(url);   // a different token means this answer is about a replaced session
    throw new Error(`401 Unauthorized: ${errorText}`);
  }

  if (!res.ok) {
    let detailText = '', code = null;
    const text = await res.text();
    try {
      const { detail } = JSON.parse(text);
      if (Array.isArray(detail)) detailText = detail.map((d) => String(d.msg).replace(/^Value error,\s*/i, '')).join(' ');
      else if (typeof detail === 'string') detailText = detail;
      else if (detail && typeof detail.message === 'string') { detailText = detail.message; code = detail.code ?? null; }
    } catch {
      const t = (text || '').trim();
      detailText = /^<!doctype\s+html|^<html\b/i.test(t) ? `Communication error with the server (${res.status}).` : t;
    }
    const error = new Error(detailText || `API Error (${res.status})`);
    error.status = res.status; error.code = code;
    throw error;
  }
  return res.json();
}
```

Components never inspect error strings for `<!DOCTYPE`; that is `fetchJson`'s job. A 403 with `code ===
'account_disabled'` is the only 403 that ends the session (sockets/live updates read it too).

## 2. `LoginPage.jsx`

- Hooks first, then redirect (the sibling returns `<Navigate>` before `useState`; do not copy that).
- Fields: `type="email"` with `autoComplete="username"`, `type=password|text` toggle with `autoComplete="current-password"`, `aria-label`s.
- On submit: client-side required check → `toast.error`; call `fetchJson(`${API_BASE}/auth/login`, {method:'POST', body})`; on success `setToken`, `setCurrentUserStored(data.user)`, `window.dispatchEvent(new Event('auth-change'))`, navigate to `location.state?.from?.pathname` or the default page.
- Errors: `toast.error(err.message)` (429 lockout and 401 messages already come from the server). Never `alert()`.
- Disable the button and show a spinner while `loading`. Do not reveal which of email/password was wrong.

```jsx
export default function LoginPage({ onLoginSuccess }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);

  if (getToken()) return <Navigate to={location.state?.from?.pathname || '/admin/dashboard'} replace />;
  // ...handleSubmit as above...
}
```

## 3. `ProtectedRoute.jsx`

Responsibilities, in order:

1. `token` state from `getToken()`, kept in sync with the `auth-change` event.
2. Refresh the profile on load: `fetchJson(`${API_BASE}/auth/me`)` → `setCurrentUserStored(me)`; also listen to `user-updated`.
3. Open live sockets / presence heartbeats only when `token` exists **and** `!currentUser?.must_change_password`.
4. `!token` → `<Navigate to="/admin/login" replace state={{ from: location }} />`.
5. `currentUser?.must_change_password` → render **only** the change-password card (`<ChangePasswordForm temporary onChanged={refreshUser}/>` + a sign-out button). Nothing else is reachable; the API enforces it too (403).
6. Otherwise `<Sidebar/>` + `<Outlet/>`.

## 4. `AdminRoute.jsx`

```jsx
export default function AdminRoute() {
  const currentUser = getCurrentUserStored();
  if (!currentUser?.is_admin) return <Navigate to="/admin/vacancies" replace />;
  return <Outlet />;
}
```

UX only. Admin pages must still call admin-only endpoints that return 403 for others. Root also counts as admin
(`is_admin` is always true for root by the DB CHECK).

Route tree: `/admin/login` public → `<ProtectedRoute>` → `<AdminRoute>` children → `*` redirect.

## 5. `ChangePasswordForm.jsx`

- `MIN_LENGTH = 10`, `maxLength={72}` on new/confirm; mirrors `ChangePasswordRequest`.
- Fields: read-only account email (`autoComplete="username"`, so password managers pick the right login), current (or "temporary") password, new, confirm.
- `canSubmit = current && next.length >= MIN_LENGTH && confirm === next && !saving`.
- Submit via **`fetchNewToken`**, not `fetchJson`, then `toast.success(...)`, clear fields, `onChanged?.()`.
- Copy: "Changing it signs you out of other devices."

## 6. Static guard test (`security.guard.test.js`)

Vitest scans every non-test file under `src/` and fails with `file:line` and a fix hint when it finds:

- `dangerouslySetInnerHTML` without `renderMarkdownSafe|sanitizeHtml|sanitizeEmailHtml|DOMPurify.sanitize` within 4 lines;
- `.innerHTML=`, `.outerHTML=`, `insertAdjacentHTML(`; `document.write(` without importing `escapeHtml`;
- raw `marked(` outside `utils/sanitize.js`;
- native `alert(`/`confirm(` (the app's `useDialog().confirm` is allowed);
- `localStorage.setItem(` with a token-like word (`token|secret|password|jwt|api_key|bearer|credential|auth`) outside an
  allowlist that contains only `services/api.js`.

Allowlist entries need a `// TODO(security)` reason; never loosen the test to make a change pass.
Run: `cd admin-frontend && npx vitest run`.

## 7. If you choose cookies instead of Bearer (recommended for new projects) [improve]

Set the session in an `HttpOnly; Secure; SameSite=Lax` (or `Strict`) cookie, drop `localStorage` token code, send
`credentials: 'include'`, add CSRF protection for state-changing requests (double-submit token or `Origin`/`Sec-Fetch-Site`
check), keep CORS to an explicit origin list, and keep the same server-side rules (jti revocation, `iat` vs
`password_changed_at`, `must_change_password`). The `WWW-Authenticate` rule and `isSessionRejected` stay.
