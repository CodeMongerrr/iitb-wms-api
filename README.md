# Warehouse Management API

Django REST Framework backend for the warehouse management take-home. The UI, the design notes and the AI usage notes live in the UI repository, [iitb-wms-ui](https://github.com/CodeMongerrr/iitb-wms-ui).

## Runtime

- Python 3.13 (tested on 3.13.3). Django 5.2 also supports 3.10 to 3.12.
- SQLite locally, Postgres when `DATABASE_URL` is set.
- The hosted demo runs a Cloudflare Worker port of this API, in `cloudflare/` (see below).

## Local setup

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # then edit values, and export them in your shell
export SQLITE_PATH=./db.sqlite3
export EVAL_ADMIN_PASSWORD=...    # one disposable value per role, 12+ characters
export EVAL_AUDITOR_PASSWORD=...
export EVAL_TECHNICIAN_PASSWORD=...
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

`GET /health/` returns `{"status": "ok"}` without login and is the readiness path in `evaluation.json`.

## Seeding

`python manage.py seed_demo` is safe to run any number of times.

- Demo accounts are created or updated from `EVAL_<ROLE>_USERNAME` (default `demo_<role>`) and `EVAL_<ROLE>_PASSWORD`. A role with no password set is skipped. There is no default password.
- The shuttle `SH-01` is created once.
- Sample pallets and 8 days of load and unload history are created only when the database has no pallets. Rerunning never duplicates them or touches real data. The history is generated from a fixed random seed relative to the day it runs, so a fresh database always gets the same shape.

There is no destructive reset command. To start over locally, delete the SQLite file and run `migrate` and `seed_demo` again.

## Environment variables

| Variable | Used for | Default |
| --- | --- | --- |
| `SQLITE_PATH` | SQLite file path when `DATABASE_URL` is unset | `./db.sqlite3` |
| `DATABASE_URL` | Hosted Postgres connection string | unset |
| `DJANGO_SECRET_KEY` | Required when `DATABASE_URL` is set | dev key locally |
| `DJANGO_DEBUG` | `1` turns on debug | `0` |
| `DJANGO_ALLOWED_HOSTS` | Comma separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma separated UI origins | `http://localhost:5173,http://127.0.0.1:5173` |
| `LOGIN_THROTTLE_RATE` | Login attempts per IP | `30/min` |
| `EVAL_*_USERNAME`, `EVAL_*_PASSWORD` | Demo accounts for `seed_demo` | see above |

## Tests

```bash
python manage.py test
```

24 tests cover role enforcement, load validation, the database constraint that stops double booking, unload conflicts, the daily occupancy calculation, user administration and seed idempotency. Last run passed 24 of 24.

## Hosted version (Cloudflare)

The hosted API at https://iitb-wms-api.joshionchain.workers.dev is a Cloudflare Worker with a D1 (SQLite) database. Django does not run on Workers, so `cloudflare/` holds a TypeScript port of the same API.

- Same routes, request bodies, JSON responses, status codes and error messages as the Django views, so the UI and the Playwright suite run unchanged against either one.
- Same rules. `cloudflare/migrations/0001_initial.sql` has the same tables and the same partial unique indexes (one stored pallet per location, unique stored pallet number and barcode). Load writes the pallet and its operation in one D1 batch, which is a transaction. Unload uses the same conditional update, so two sessions racing get one success and one 409.
- Same password format as Django (`pbkdf2_sha256`), with 100000 iterations because Workers cap PBKDF2 there.
- One token per user, reused across logins, as DRF's authtoken does.
- `cloudflare/seed.mjs` prints idempotent seed SQL with the same demo accounts, shuttle and 8 day history shape as `seed_demo`. The history comes from a fixed seed but a different random generator, so pallet numbers differ from a Django seed while the end of day counts match.
- The login rate limit is counted per IP in D1.
- The evaluator setup above uses Django only. The Worker is just for hosting.

Deploy steps, from `cloudflare/`, with Wrangler 4 logged in.

```bash
npx wrangler d1 create iitb-wms                 # once, put the id in wrangler.toml
npx wrangler d1 migrations apply iitb-wms --remote
EVAL_ADMIN_PASSWORD=... EVAL_AUDITOR_PASSWORD=... EVAL_TECHNICIAN_PASSWORD=... node seed.mjs > seed.sql
npx wrangler d1 execute iitb-wms --remote --file seed.sql
npx wrangler deploy
```

For local runs use `--local` in place of `--remote` and `npx wrangler dev --port 8787`. Allowed UI origins and the login rate are `[vars]` in `wrangler.toml`.

## Layout

- `config/` holds settings and URL routes.
- `accounts/` holds the user model with a `role` field, the role permission classes, login and admin user management.
- `warehouse/` holds the pallet, operation and shuttle models, the load and unload rules in `services.py`, the views and the `seed_demo` command.
- `cloudflare/` holds the Worker port used for hosting, with its D1 schema, seed script and `wrangler.toml`.
