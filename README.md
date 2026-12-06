# Logistics MCP server (MVP)

An MCP server where clients will track loads, get quotes and request transportation.
Current stage: a single `hello` tool, with sign-in through OAuth 2.1 and users in SQLite.

Every request except the sign-in endpoints and `/health` needs an access token. The client (Claude)
starts the flow itself: it registers, sends the user to a sign-in page, and gets its own token.

## Run

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up -d --build
```

## Users

Only you create users, from the server. Each user signs in with their email and an access code.

```powershell
docker compose exec mcp python -m cli.users create ana@example.com "Ana" --role client --company "Company name"
```

A client belongs to one company and sees only its trips; a team member (`--role team`, no company) sees
everything. The company must already exist; add it first with
`python -m cli.users add-company "Company name"`. The command prints a generated code once; give it to the user over a private channel. Pass
`--code <code>` to choose it yourself (10 to 72 characters). Other commands: `list`,
`reset-code <email>`, `disable <email>` and `enable <email>`. Disabling a user or resetting their
code ends their sessions at once.

Sign-in limits (token lifetimes, failed attempts, lockout time) are in the `security_settings`
table, set by the migration that created it. The server stops with an error if that row is missing.

## Data

Tables (all in `backend/src/core/models.py` and `logistics_models.py`):

- `companies`, `users` (role `client` or `team`; a client has a company, a team member has none)
- `trips`: what a client may see (route, dates, unit, driver, GPS link, invoice, price)
- `trip_costs`: **internal**, one row per trip with the provider and what they charge us
- `trip_documents`: files per trip; `internal` ones are for the team only
- `provider_costs`: **internal** price quotes per provider and route, valid for `valid_days`
- `providers`, `places`: names used by the tables above
- `trip_statuses`, `equipment_types`: fixed lists set by migrations, not editable at runtime
- `business_settings`: the margin as a share of the price, in hundredths of a percent (1200 = 12%),
  how many of the lowest costs set a price (3), and the currency and tax basis of shown prices

Money is stored as whole centavos. Client-facing code must read `trips` and non-internal documents
only, and never join `trip_costs`, `provider_costs` or `providers`.

Load the demo data (adds what is missing and never changes existing rows). The file also holds demo
access codes, so use it only on a demo server:

```powershell
docker compose run --rm --no-deps -v "${PWD}\backend\seed:/seed:ro" migrate python -m cli.seed /seed/demo.json
```

## Tools

All tools are read-only and run as the signed-in user (the access token says who that is):

- `list_trips`: trips with status, route, dates and price; optional status filter
- `get_trip`: one trip by folio, with unit, driver, tracking link and documents
- `get_quote`: the current price for a route and equipment type
- `request_transport`: asks for a trip (route, equipment, product, load date). **It creates the trip
  at once**, with status "Por confirmar" and the current price, who asked and when. There is no
  approval step. Asking again for the same thing returns the existing trip. A client can only ask for
  its own company; the team must name the company. A route with no current quote is refused.
- `hello`: connection check

A load date before today is refused. Rules not enforced yet (to add later): limits on open requests per company,
which routes or products are accepted, and automatic carrier assignment. Until then, anyone with an
account can create trips, so create accounts carefully.

A client sees only its own company's trips and only non-internal documents. A trip of another company
answers exactly like one that does not exist. The team sees every company, plus the provider, the
provider cost, the gross margin, internal documents and how each quote was built.

Quote rule: `price = average(the 3 lowest current provider costs) / (1 - margin)`, rounded up to the
peso. A cost is current through `quoted_on + valid_days` (that last day counts). Each provider counts
once, with its most recent cost, and the equipment type must match. With fewer than three current
costs there is no automatic price: `get_quote` says so and `request_transport` refuses. The margin
(`margin_bps`) and the number of costs (`quote_sample_size`) are in `business_settings`, and the
database refuses a margin of 100% or more. A price is valid until the first of its costs expires.
A provider whose most recent cost has expired does not count, even if an older cost of theirs would
still be current. Every price comes with its `currency` and `prices_include_tax`, both settings in
`business_settings` (the demo uses MXN, before VAT).

## Connect from Claude

People who only use the server should read the [user guide](docs/USER_GUIDE.md).

In Claude: Customize > Connectors > Add > Add custom connector, enter `<PUBLIC_URL>/mcp` and
choose OAuth when asked. Claude opens the sign-in page; the user enters their email and code and
Claude gets its token on its own. `PUBLIC_URL` in `.env` must be the same address (the ngrok URL).

## Expose with ngrok

```powershell
ngrok http 8020 --host-header=rewrite
```

The MCP URL is the forwarding URL ngrok prints, followed by `/mcp`. Use the same port as
`MCP_HOST_PORT`. `--host-header=rewrite` is required, because the server only accepts the hosts in
`MCP_ALLOWED_HOSTS`.

If ngrok fails with `ERR_NGROK_334`, another tunnel on the same account already holds your domain.
Stop that one first. Do not use `--pooling-enabled`: it would split traffic between the two projects.

## Gmail push notifications

Google Pub/Sub pushes Gmail changes to `POST <PUBLIC_URL>/api/webhooks/gmail?token=<GMAIL_WEBHOOK_TOKEN>`.
Set the push endpoint of the subscription to that URL and put the same random value in `.env`. A
request with a missing or wrong token gets 401. A valid notification gets 204, which stops Pub/Sub
retrying; the server does not read mail yet. `users.watch` expires after at most 7 days, so call it
again daily.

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
- `backend/src/core/oauth_provider.py`: the SDK's OAuth provider interface, backed by the database
- `backend/src/services/oauth_store.py`: clients, pending sign-ins, codes and tokens
- `backend/src/api/login.py`: the sign-in page
- `backend/src/api/trip_tools.py`: the tools; `backend/src/services/trips.py`, `quotes.py`, `access.py`: what each user may see
- `backend/src/core/models.py`, `logistics_models.py`: database tables
- `backend/src/services/seed.py`, `backend/cli/seed.py`: demo data loader (`backend/seed/demo.json`)
- `backend/src/services/accounts.py`: users, access codes and the sign-in check
- `backend/cli/users.py`: user commands
- `backend/migrations/`: database schema (Alembic), applied by the `migrate` container
- `docker-compose.yml`: the container, published on 127.0.0.1 only
