# Warehouse Management API

Django REST Framework backend for the warehouse management take-home. The UI, the design notes and the AI usage notes live in the UI repository, [iitb-wms-ui](https://github.com/CodeMongerrr/iitb-wms-ui).

## Runtime

- Python 3.13 (tested on 3.13.3). Django 5.2 also supports 3.10 to 3.12.
- SQLite locally, Postgres when `DATABASE_URL` is set.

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

## Local and hosted differences

- Local uses SQLite. The hosted API uses free Neon Postgres through `DATABASE_URL`, with the same migrations.
- Hosted runs under gunicorn on Render's free plan (`render.yaml`). It sleeps after inactivity, so the first request can take up to a minute.
- Hosted start runs `migrate` and `seed_demo` each time. That keeps demo passwords in sync with Render's env values and never adds duplicate data.
- The login rate limit is stored in process memory, so each gunicorn worker counts separately.

## Layout

- `config/` holds settings and URL routes.
- `accounts/` holds the user model with a `role` field, the role permission classes, login and admin user management.
- `warehouse/` holds the pallet, operation and shuttle models, the load and unload rules in `services.py`, the views and the `seed_demo` command.
