# Logistics MCP server (MVP)

An MCP server where clients will track loads, get quotes and request transportation.
Current stage: a single `hello` tool, with client accounts in SQLite.

Every request except `/health` needs a personal API key (`Authorization: Bearer <key>`).

## Run

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up -d --build
```

## Client accounts

Only you create accounts, from the server. The key is printed once; only its hash is stored.

```powershell
docker compose exec mcp python -m cli.users create client@example.com "Client name"
```

```powershell
docker compose exec mcp python -m cli.users list
```

`rotate <email>` replaces a lost or leaked key, `disable <email>` blocks a client and `enable <email>`
lets them back in. All three take effect on the next request. Keys do not expire.

## Connect from Claude

In Claude: Customize > Connectors > Add > Add custom connector. Enter the MCP URL, choose **API key**
as the sign-in method, send it as **Authorization: Bearer** and paste the key. Give each person their
own key. On Team and Enterprise plans the key is set once for the organization, so every member of
that client shares one account.

## Expose with ngrok

```powershell
ngrok http 8020 --host-header=rewrite
```

The MCP URL is the forwarding URL ngrok prints, followed by `/mcp`. Use the same port as
`MCP_HOST_PORT`. `--host-header=rewrite` is required, because the server only accepts the hosts in
`MCP_ALLOWED_HOSTS`.

If ngrok fails with `ERR_NGROK_334`, another tunnel on the same account already holds your domain.
Stop that one first. Do not use `--pooling-enabled`: it would split traffic between the two projects.

## Develop

```powershell
cd backend
```

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\python -m ruff check src cli tests migrations
```

## Layout

- `backend/src/main.py`: builds the HTTP app
- `backend/src/api/server.py`: MCP tools and routes
- `backend/src/core/config.py`: required environment settings
- `backend/src/core/auth.py`: API key check on every request; sets `scope["user_id"]`
- `backend/src/core/models.py`: database tables
- `backend/src/services/accounts.py`: accounts and keys
- `backend/cli/users.py`: account commands
- `backend/migrations/`: database schema (Alembic), applied by the `migrate` container
- `docker-compose.yml`: the container, published on 127.0.0.1 only
