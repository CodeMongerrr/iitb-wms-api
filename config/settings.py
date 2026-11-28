"""Django settings. Everything that differs between local and hosted comes from env vars."""
import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG and os.environ.get("DATABASE_URL"):
        raise RuntimeError("DJANGO_SECRET_KEY must be set when DATABASE_URL is used")
    # Local/evaluation only: a fixed dev key is fine because nothing here is a real secret.
    SECRET_KEY = "local-dev-key-not-for-production"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")
# Vercel sets these to the deployment and production hostnames.
ALLOWED_HOSTS += [os.environ[k] for k in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL") if os.environ.get(k)]
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "rest_framework.authtoken",
    "accounts",
    "warehouse",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# Hosted: DATABASE_URL (Postgres). Local/evaluation: SQLite at SQLITE_PATH.
if os.environ.get("DATABASE_URL"):
    # Serverless functions are short lived, so they open a connection per request (Neon pools them).
    conn_max_age = 0 if os.environ.get("VERCEL") else 60
    DATABASES = {"default": dj_database_url.config(conn_max_age=conn_max_age, ssl_require=True)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
            # Take the write lock when a transaction starts and wait for it, so two sessions
            # unloading at once get one success and one 409 instead of "database is locked".
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
        }
    }

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    # Throttles key on the client IP. Locally trust only REMOTE_ADDR, so a forged
    # X-Forwarded-For cannot reset the login limit. Vercel's edge sets that header to the real client.
    "NUM_PROXIES": 1 if os.environ.get("VERCEL") else 0,
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"  # daily occupancy buckets are IST calendar days
USE_I18N = False
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG and os.environ.get("DATABASE_URL"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
