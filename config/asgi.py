import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_asgi_application()

from fuel.warmup import warm_fuel_data  # noqa: E402

warm_fuel_data()
