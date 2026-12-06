# Logistics MCP server (MVP)

An MCP server where clients will track loads, get quotes and request transportation.
Current stage: hello world, with a single `hello` tool and no database yet. SQLite is the planned store.

**The `/mcp` endpoint has no authentication.** Add it before any tool touches real data.

## Run

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up -d --build
```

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
.venv\Scripts\python -m ruff check src tests
```

## Layout

- `backend/src/main.py`: builds the HTTP app
- `backend/src/api/server.py`: MCP tools and routes
- `backend/src/core/config.py`: required environment settings
- `docker-compose.yml`: the container, published on 127.0.0.1 only
