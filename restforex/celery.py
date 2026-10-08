import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "restforex.settings")   # was the non-existent config.settings

app = Celery("restforex")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
