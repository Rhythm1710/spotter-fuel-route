"""Django settings for the fuel-route assessment.

The app does not use a database. Stop coordinates and the spatial index live
in memory, loaded from data/stops.json.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") not in {"0", "false", "False"}
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if host.strip()]

INSTALLED_APPS = [
    "fuel.apps.FuelConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# OpenStreetMap tile servers reject requests without a Referer. Django's
# default (same-origin) strips it, so the map would show "Access blocked" tiles.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

# No models. SQLite is here only so Django's checks have a default connection.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# Router. The public OSRM demo server needs no key. Point this at a
# self-hosted router for anything beyond light use.
OSRM_BASE_URL = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
NOMINATIM_BASE_URL = os.environ.get("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org")
HTTP_USER_AGENT = os.environ.get("HTTP_USER_AGENT", "spotter-fuel-route/1.0 (assessment)")

FUEL_RANGE_MILES = float(os.environ.get("FUEL_RANGE_MILES", "500"))
FUEL_MPG = float(os.environ.get("FUEL_MPG", "10"))
FUEL_CORRIDOR_MILES = float(os.environ.get("FUEL_CORRIDOR_MILES", "10"))

DATA_DIR = BASE_DIR / "data"
FUEL_CSV_PATH = DATA_DIR / "fuel-prices.csv"
CITIES_PATH = DATA_DIR / "us_cities.csv"
STOPS_PATH = DATA_DIR / "stops.json"

ROUTE_CACHE_SECONDS = int(os.environ.get("ROUTE_CACHE_SECONDS", str(24 * 60 * 60)))
GEOCODE_CACHE_SECONDS = int(os.environ.get("GEOCODE_CACHE_SECONDS", str(7 * 24 * 60 * 60)))

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": str(BASE_DIR / "var" / "cache"),
        "TIMEOUT": ROUTE_CACHE_SECONDS,
        "OPTIONS": {"MAX_ENTRIES": 500},
    }
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
