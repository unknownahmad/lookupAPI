import json
import socket
import unittest
from unittest.mock import MagicMock, patch

import requests

from functions import api_directory

PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def _make_json_stream_response(payload_obj, status_code=200, headers=None):
    raw_bytes = json.dumps(payload_obj).encode("utf-8")
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers if headers is not None else {}
    resp.encoding = "utf-8"
    resp.raise_for_status.return_value = None
    resp.iter_content.return_value = [raw_bytes]
    return resp


class TestAPIDirectory(unittest.TestCase):
    def setUp(self):
        api_directory.cached_apis = None
        dns_patcher = patch("functions.validators.socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
        self.mock_getaddrinfo = dns_patcher.start()
        self.addCleanup(dns_patcher.stop)

    def tearDown(self):
        api_directory.cached_apis = None

    def test_search_apis_by_name_and_provider(self):
        apis = [
            {"name": "Open-Meteo Weather API", "provider": "open-meteo.com"},
            {"name": "GitHub REST API", "provider": "github.com"},
            {"name": "Stripe Payments", "provider": "stripe.com"},
        ]

        by_name = api_directory.search_apis("weather", apis)
        self.assertEqual(len(by_name), 1)
        self.assertEqual(by_name[0]["name"], "Open-Meteo Weather API")

        by_provider = api_directory.search_apis("GITHUB.COM", apis)
        self.assertEqual(len(by_provider), 1)
        self.assertEqual(by_provider[0]["provider"], "github.com")

        all_apis = api_directory.search_apis("   ", apis)
        self.assertEqual(all_apis, apis)

        no_matches = api_directory.search_apis("nonexistent-service", apis)
        self.assertEqual(no_matches, [])

        self.assertEqual(api_directory.search_apis("github", "not-a-list"), [])
        self.assertEqual(api_directory.search_apis("github", ["bad-item", apis[1]]), [apis[1]])

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_parses_valid_payload_and_caches(self, mock_get):
        payload = {
            "weather.example": {
                "versions": {
                    "1.0": {
                        "externalDocs": {"url": "https://docs.weather.example"},
                        "swaggerUrl": "https://weather.example/openapi.json",
                        "info": {
                            "title": " Weather API ",
                            "version": "1.0.1",
                            "description": "Forecast data",
                        },
                    }
                }
            },
            "contact.example": {
                "versions": {
                    "2.0": {
                        "swaggerUrl": "https://contact.example/swagger.json",
                        "info": {
                            "title": "Contact API",
                            "contact": {"url": "https://contact.example/docs"},
                        },
                    }
                }
            },
            "origin.example": {
                "versions": {
                    "v3": {
                        "info": {
                            "title": "Origin API",
                            "x-origin": [{"url": "https://origin.example/spec.yaml"}],
                        }
                    }
                }
            },
        }
        mock_response = _make_json_stream_response(payload)
        mock_get.return_value = mock_response

        results = api_directory.get_api_directory(force_refresh=True)
        self.assertEqual(len(results), 3)
        self.assertEqual(
            results[0],
            {
                "name": "Weather API",
                "provider": "weather.example",
                "version": "1.0.1",
                "description": "Forecast data",
                "documentation_url": "https://docs.weather.example",
                "specification_url": "https://weather.example/openapi.json",
            },
        )
        self.assertEqual(results[1]["version"], "2.0")
        self.assertEqual(results[1]["documentation_url"], "https://contact.example/docs")
        self.assertEqual(results[1]["description"], "No description available")
        self.assertEqual(results[2]["documentation_url"], "https://origin.example/spec.yaml")

        cached_results = api_directory.get_api_directory()
        self.assertEqual(cached_results, results)
        mock_get.assert_called_once()
        mock_response.close.assert_called_once()

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_handles_non_dict_payload(self, mock_get):
        mock_response = _make_json_stream_response(["unexpected", "list"])
        mock_get.return_value = mock_response

        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_handles_invalid_json_and_request_error(self, mock_get):
        bad_json_response = MagicMock(status_code=200, headers={}, encoding="utf-8")
        bad_json_response.raise_for_status.return_value = None
        bad_json_response.iter_content.return_value = [b"{invalid json"]
        mock_get.return_value = bad_json_response

        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])
        bad_json_response.close.assert_called_once()

        mock_get.side_effect = requests.exceptions.RequestException("Network failure")
        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_blocks_unsafe_redirect_and_oversized_payload(self, mock_get):
        redirect_resp = MagicMock(
            status_code=302,
            headers={"Location": "http://127.0.0.1/private.json"},
        )
        mock_get.return_value = redirect_resp

        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])
        mock_get.assert_called_once()
        redirect_resp.close.assert_called_once()

        oversized_resp = _make_json_stream_response(
            {"big.example": {"versions": {"1.0": {"info": {"title": "X" * 200}}}}},
            headers={"Content-Length": "10"},
        )
        mock_get.return_value = oversized_resp

        self.assertEqual(api_directory.get_api_directory(force_refresh=True, max_bytes=50), [])
        oversized_resp.close.assert_called_once()

    def test_parse_directory_payload_handles_malformed_entries(self):
        malformed_payload = {
            "not-a-dict-provider": "invalid",
            "bad-versions": {"versions": ["invalid"]},
            "bad-version-entry": {
                "versions": {
                    "1.0": "not-a-dict",
                    "2.0": {"info": "not-a-dict", "swaggerUrl": "https://example.com/spec.json"},
                }
            },
        }
        parsed = api_directory._parse_directory_payload(malformed_payload)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["name"], "Unknown API")
        self.assertEqual(parsed[0]["provider"], "bad-version-entry")
        self.assertEqual(parsed[0]["version"], "2.0")
        self.assertEqual(parsed[0]["description"], "No description available")
        self.assertEqual(parsed[0]["specification_url"], "https://example.com/spec.json")

    def test_get_endpoints_extracts_supported_unique_methods(self):
        spec = {
            "paths": {
                "/items": {
                    "parameters": [{"name": "limit", "in": "query"}],
                    "get": {"summary": " List items "},
                    "GET": {"summary": "Duplicate GET should be skipped"},
                    "post": {"summary": "Create item"},
                    "options": {"summary": "Unsupported method"},
                    "head": {"summary": "Also unsupported"},
                },
                "/items/{id}": {
                    "put": {"summary": ""},
                    "patch": "not-a-dict-details",
                    "delete": {"summary": "Delete item"},
                },
                "/broken": "not-a-dict-path",
            }
        }
        endpoints = api_directory.get_endpoints(spec)
        self.assertEqual(
            endpoints,
            [
                {"method": "GET", "path": "/items", "summary": "List items"},
                {"method": "POST", "path": "/items", "summary": "Create item"},
                {"method": "PUT", "path": "/items/{id}", "summary": "No summary available"},
                {"method": "PATCH", "path": "/items/{id}", "summary": "No summary available"},
                {"method": "DELETE", "path": "/items/{id}", "summary": "Delete item"},
            ],
        )

    def test_get_endpoints_handles_missing_or_invalid_paths(self):
        self.assertEqual(api_directory.get_endpoints({}), [])
        self.assertEqual(api_directory.get_endpoints({"paths": ["not-a-dict"]}), [])

    @patch("functions.api_directory.requests.get")
    def test_get_api_details_parses_openapi_and_handles_failures(self, mock_get):
        spec_response = _make_json_stream_response(
            {
                "servers": [{"url": "https://api.example.com/v1"}],
                "externalDocs": {"url": "https://docs.example.com"},
                "info": {"title": "Example API", "version": "1.2", "description": "Test spec"},
                "paths": {"/health": {"get": {"summary": "Health check"}}},
            }
        )
        mock_get.return_value = spec_response

        api_entry = {
            "name": "Fallback Name",
            "provider": "example.com",
            "version": "1.0",
            "specification_url": "https://example.com/openapi.json",
        }
        details = api_directory.get_api_details(api_entry)
        self.assertIsNotNone(details)
        self.assertEqual(details["name"], "Example API")
        self.assertEqual(details["base_url"], "https://api.example.com/v1")
        self.assertEqual(details["documentation_url"], "https://docs.example.com")
        self.assertEqual(
            details["endpoints"],
            [{"method": "GET", "path": "/health", "summary": "Health check"}],
        )

        self.assertIsNone(api_directory.get_api_details({"name": "Missing spec URL"}))

        mock_get.side_effect = requests.exceptions.Timeout("Timed out")
        self.assertIsNone(api_directory.get_api_details(api_entry))

        mock_get.side_effect = None
        bad_spec_response = _make_json_stream_response(["invalid"])
        mock_get.return_value = bad_spec_response
        self.assertIsNone(api_directory.get_api_details(api_entry))

    @patch("functions.api_directory.requests.get")
    def test_get_api_details_rejects_unsafe_spec_urls_without_fetching(self, mock_get):
        unsafe_urls = [
            "http://localhost:8000/openapi.json",
            "http://127.0.0.1/openapi.json",
            "http://10.0.0.5/openapi.json",
            "http://169.254.169.254/latest/meta-data/",
            "https://user:pass@example.com/openapi.json",
        ]
        for url in unsafe_urls:
            with self.subTest(url=url):
                result = api_directory.get_api_details({"name": "Bad", "specification_url": url})
                self.assertIsNone(result)

        mock_get.assert_not_called()

    @patch("functions.api_directory.requests.get")
    def test_get_api_details_blocks_unsafe_redirect_and_oversized_spec(self, mock_get):
        api_entry = {
            "name": "Example",
            "provider": "example.com",
            "version": "1.0",
            "specification_url": "https://example.com/openapi.json",
        }

        unsafe_redirect = MagicMock(
            status_code=302,
            headers={"Location": "http://127.0.0.1/secret.json"},
        )
        mock_get.return_value = unsafe_redirect
        self.assertIsNone(api_directory.get_api_details(api_entry))
        mock_get.assert_called_once()
        unsafe_redirect.close.assert_called_once()

        mock_get.reset_mock()
        safe_redirect = MagicMock(
            status_code=302,
            headers={"Location": "https://cdn.example.com/v2/openapi.json"},
        )
        spec_response = _make_json_stream_response(
            {
                "servers": [{"url": "https://cdn.example.com/v2"}],
                "info": {"title": "Redirected API", "version": "2.0"},
                "paths": {"/ping": {"get": {"summary": "Ping"}}},
            }
        )
        mock_get.side_effect = [safe_redirect, spec_response]

        details = api_directory.get_api_details(api_entry)
        self.assertIsNotNone(details)
        self.assertEqual(details["name"], "Redirected API")
        self.assertEqual(details["endpoints"], [{"method": "GET", "path": "/ping", "summary": "Ping"}])
        self.assertEqual(mock_get.call_count, 2)

        mock_get.reset_mock()
        mock_get.side_effect = None
        oversized_spec = _make_json_stream_response(
            {"info": {"title": "Large Spec"}, "paths": {"/" + "a" * 200: {}}},
            headers={"Content-Length": "15"},
        )
        mock_get.return_value = oversized_spec
        self.assertIsNone(api_directory.get_api_details(api_entry, max_bytes=50))
        oversized_spec.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
