import json
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.analysis.explain import SCHEMA_KEYS
from . import llm

GOOD = json.dumps({k: ("x" if t is str else ["a"]) for k, t in SCHEMA_KEYS.items()})


class FakeResp:
    def __init__(self, data): self._d = data
    def raise_for_status(self): pass
    def json(self): return self._d


class LlmClientTests(SimpleTestCase):
    @override_settings(LLM_PROVIDER="none")
    def test_unconfigured_returns_none_without_network(self):
        with mock.patch("requests.post") as post:
            self.assertIsNone(llm.complete({"a": 1}))
            post.assert_not_called()

    @override_settings(LLM_PROVIDER="openai", OPENAI_API_KEY="k")
    def test_openai_response_parsing(self):
        data = {"output": [{"type": "message", "content": [{"type": "output_text", "text": GOOD}]}]}
        with mock.patch("requests.post", return_value=FakeResp(data)):
            self.assertEqual(llm.complete({"a": 1}), GOOD)

    @override_settings(LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="k")
    def test_anthropic_response_parsing(self):
        with mock.patch("requests.post", return_value=FakeResp({"content": [{"type": "text", "text": GOOD}]})):
            self.assertEqual(llm.complete({"a": 1}), GOOD)

    @override_settings(LLM_PROVIDER="google", GOOGLE_API_KEY="k", GOOGLE_MODEL="gemini-test")
    def test_google_response_parsing(self):
        data = {"candidates": [{"content": {"parts": [{"text": GOOD}]}}]}
        with mock.patch("requests.post", return_value=FakeResp(data)) as post:
            self.assertEqual(llm.complete({"a": 1}), GOOD)
        self.assertIn("gemini-test:generateContent", post.call_args.args[0])

    @override_settings(LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="k")
    def test_network_failure_falls_back_to_none(self):
        import requests
        with mock.patch("requests.post", side_effect=requests.ConnectionError("down")):
            self.assertIsNone(llm.complete({"a": 1}))
