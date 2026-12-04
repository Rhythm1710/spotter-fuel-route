import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# Boot cost, not first-request cost. Management commands never import this module.
from fuel.warmup import warm_fuel_data  # noqa: E402

warm_fuel_data()
