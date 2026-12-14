import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import requests

from functions.api_tester import format_response_body, send_api_request, send_get_request


class TestAPITester(unittest.TestCase):
    @patch("functions.api_tester.requests.get")
    def test_successful_http_get_json_response(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.reason = "OK"
        mock_response.url = "https://api.example.com/items?limit=5"
        mock_response.headers = {"Content-Type": "application/json; charset=utf-8"}
        mock_response.text = '{"items": [1, 2], "count": 2}'
        mock_get.return_value = mock_response

        result = send_get_request(
            "https://api.example.com/items",
            params={"limit": 5},
            headers={"Accept": "application/json"},
            timeout=10,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "GET")
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(result["reason"], "OK")
        self.assertTrue(result["is_json"])
        self.assertEqual(result["error"], "")
        self.assertFalse(result["rate_limited"])
        self.assertEqual(result["final_url"], "https://api.example.com/items?limit=5")
        self.assertEqual(json.loads(result["body"]), {"items": [1, 2], "count": 2})
        self.assertIn('  "items": [', result["body"])

        mock_get.assert_called_once_with(
            "https://api.example.com/items",
            params={"limit": "5"},
            headers={"Accept": "application/json"},
            timeout=10,
        )

    @patch("functions.api_tester.requests.get")
    def test_http_error_responses(self, mock_get):
        error_response = MagicMock()
        error_response.status_code = 404
        error_response.reason = "Not Found"
        error_response.url = "https://api.example.com/missing"
        error_response.headers = {"Content-Type": "application/json"}
        error_response.text = '{"detail": "Not found"}'
        mock_get.return_value = error_response

        result_404 = send_get_request("https://api.example.com/missing")
        self.assertFalse(result_404["ok"])
        self.assertEqual(result_404["status_code"], 404)
        self.assertFalse(result_404["rate_limited"])
        self.assertIn("HTTP 404 Not Found", result_404["error"])

        rate_limit_response = MagicMock()
        rate_limit_response.status_code = 429
        rate_limit_response.reason = "Too Many Requests"
        rate_limit_response.url = "https://api.example.com/items"
        rate_limit_response.headers = {"Content-Type": "text/plain", "Retry-After": "30"}
        rate_limit_response.text = "Slow down"
        mock_get.return_value = rate_limit_response

        result_429 = send_get_request("https://api.example.com/items")
        self.assertFalse(result_429["ok"])
        self.assertEqual(result_429["status_code"], 429)
        self.assertTrue(result_429["rate_limited"])
        self.assertIn("Retry after 30s.", result_429["error"])

    @patch("functions.api_tester.requests.get")
    def test_timeout_handling(self, mock_get):
        mock_get.side_effect = requests.exceptions.Timeout("Read timed out")

        result = send_get_request("https://api.example.com/slow", timeout=5)

        self.assertFalse(result["ok"])
        self.assertIsNone(result["status_code"])
        self.assertEqual(result["reason"], "Timeout")
        self.assertIn("timed out after 5 seconds", result["error"])
        self.assertEqual(result["final_url"], "https://api.example.com/slow")

    @patch("functions.api_tester.requests.get")
    def test_invalid_url_rejection(self, mock_get):
        for bad_url in ("not-a-valid-url", "ftp://example.com/file", ""):
            with self.subTest(url=bad_url):
                result = send_get_request(bad_url)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])

        mock_get.assert_not_called()

    @patch("functions.api_tester.requests.get")
    def test_invalid_http_method_rejection(self, mock_get):
        for method in ("POST", "DELETE", "put"):
            with self.subTest(method=method):
                result = send_api_request(method, "https://api.example.com/items")
                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], "Unsupported Method")
                self.assertIn("Only GET requests are supported", result["error"])

        mock_get.assert_not_called()

    def test_format_response_body_json_and_truncation(self):
        valid_json_resp = SimpleNamespace(
            headers={"Content-Type": "application/json"},
            text='{"ok":true,"nested":{"a":1}}',
        )
        formatted, is_json, warning = format_response_body(valid_json_resp)
        self.assertTrue(is_json)
        self.assertEqual(warning, "")
        self.assertEqual(formatted, '{\n  "ok": true,\n  "nested": {\n    "a": 1\n  }\n}')

        invalid_json_resp = SimpleNamespace(
            headers={"Content-Type": "application/json"},
            text="{not valid json",
        )
        formatted_bad, is_json_bad, warning_bad = format_response_body(invalid_json_resp)
        self.assertFalse(is_json_bad)
        self.assertEqual(formatted_bad, "{not valid json")
        self.assertIn("not valid JSON", warning_bad)

        plain_text_resp = SimpleNamespace(
            headers={"Content-Type": "text/plain"},
            text="hello world",
        )
        formatted_txt, is_json_txt, warning_txt = format_response_body(plain_text_resp)
        self.assertFalse(is_json_txt)
        self.assertEqual(formatted_txt, "hello world")
        self.assertEqual(warning_txt, "")

        large_resp = SimpleNamespace(
            headers={"Content-Type": "text/plain"},
            text="A" * 120,
        )
        truncated, is_json_large, trunc_warning = format_response_body(large_resp, max_chars=50)
        self.assertFalse(is_json_large)
        self.assertTrue(truncated.startswith("A" * 50))
        self.assertIn("... [Truncated:", truncated)
        self.assertIn("exceeded 50 characters", trunc_warning)


if __name__ == "__main__":
    unittest.main()
