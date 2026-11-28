# Warehouse Management API

Django REST Framework backend for the warehouse management take-home. The UI, the design notes and the AI usage notes live in the UI repository, [iitb-wms-ui](https://github.com/CodeMongerrr/iitb-wms-ui).

## Runtime

- Python 3.13 (tested on 3.13.3). Django 5.2 also supports 3.10 to 3.12.
- SQLite locally, Postgres when `DATABASE_URL` is set.
- Hosted, this same Django app runs on Vercel's free Python runtime with a free Neon Postgres database (see below).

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

27 tests cover role enforcement, load validation, the database constraint that stops double booking, unload conflicts, the daily occupancy calculation, user administration, seed idempotency and the fixes from the security review (login throttle, odd login bodies, non ASCII codes, case insensitive usernames). Last run passed 27 of 27.

## Hosted version (Vercel and Neon)

The hosted API at https://iitb-wms-api.vercel.app is this Django code, deployed to Vercel's free Python runtime (`vercel.json`), with a free Neon Postgres database in the same US West region.

- `config/wsgi.py` exposes `app` for Vercel. Settings add Vercel's hostnames to `ALLOWED_HOSTS` and open one database connection per request, because serverless functions are short lived.
- Production env values on Vercel are `DATABASE_URL`, `DJANGO_SECRET_KEY`, `CORS_ALLOWED_ORIGINS` and `LOGIN_THROTTLE_RATE`.
- Migrations and `seed_demo` are run from a workstation against the Neon `DATABASE_URL`, with the hosted demo passwords in the `EVAL_*` variables. Both are safe to repeat.
- Each request runs in a fresh or reused short-lived function, so the first request after a quiet period is slower (a cold start), and Neon's compute also sleeps when idle.
- The login rate limit is held in memory, so each function instance counts separately. It still slows guessing, but less strictly than a single server.
- Local evaluation is unchanged, SQLite and `runserver`.

Deploy, from this folder, with the Vercel CLI signed in.

```bash
vercel link --project iitb-wms-api
vercel env add DATABASE_URL production   # and the other three
DATABASE_URL=... DJANGO_SECRET_KEY=... python manage.py migrate --noinput
DATABASE_URL=... DJANGO_SECRET_KEY=... EVAL_ADMIN_PASSWORD=... EVAL_AUDITOR_PASSWORD=... EVAL_TECHNICIAN_PASSWORD=... python manage.py seed_demo
vercel deploy --prod
```

## Layout

- `config/` holds settings and URL routes.
- `accounts/` holds the user model with a `role` field, the role permission classes, login and admin user management.
- `warehouse/` holds the pallet, operation and shuttle models, the load and unload rules in `services.py`, the views and the `seed_demo` command.
- `vercel.json` deploys the app to Vercel for the hosted demo.
