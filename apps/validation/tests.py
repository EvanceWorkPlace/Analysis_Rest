from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.signals.tests import load_fixture
from .services.runner import run_validation


class ValidationTests(TestCase):
    def setUp(self):
        cache.clear()
        load_fixture()
        self.user = get_user_model().objects.create_user("analyst", password="s3cure-passw0rd!")

    def test_confusion_counts_add_up(self):
        run = run_validation("USD/ZAR", "15m")
        self.assertEqual(run.tp + run.fp + run.tn + run.fn, run.result["total"])
        self.assertIn("breakeven_precision", run.result)

    def test_api(self):
        c = APIClient(); c.force_authenticate(self.user)
        self.assertEqual(c.get("/api/validation/latest/").json()["run"], None)
        self.assertEqual(c.post("/api/validation/run/", {"pair": "USD/ZAR", "timeframe": "15m"}, format="json").status_code, 201)
        self.assertIsNotNone(c.get("/api/validation/latest/?pair=USD/ZAR").json()["run"])
        self.assertEqual(c.get("/api/validation/forward/").status_code, 200)
