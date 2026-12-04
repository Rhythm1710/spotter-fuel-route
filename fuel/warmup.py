"""Load the stop index and the city table once per process."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def warm_fuel_data() -> None:
    """Build the in-memory stop index and city table.

    Called from the WSGI and ASGI entrypoints so gunicorn, uvicorn, and
    runserver pay this cost at boot. Tests and management commands do not
    import those entrypoints, so they skip it.
    """
    try:
        from django.conf import settings

        from fuel.services.geocode import warm_cities
        from fuel.services.stops_index import get_stop_index

        get_stop_index(settings.STOPS_PATH)
        warm_cities()
    except Exception:
        logger.exception("fuel data warmup failed")
