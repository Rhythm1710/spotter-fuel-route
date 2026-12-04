import logging
import sys

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class FuelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "fuel"
    verbose_name = "Fuel routes"

    def ready(self):
        # Tests and the data command should not pay for the full index.
        argv = set(sys.argv)
        if argv & {"test", "check", "prepare_stops", "makemigrations", "migrate", "shell"}:
            return
        if "runserver" not in argv:
            return
        try:
            from django.conf import settings

            from fuel.services.geocode import warm_cities
            from fuel.services.stops_index import get_stop_index

            get_stop_index(settings.STOPS_PATH)
            warm_cities()
        except Exception:
            logger.exception("fuel data warmup failed")
