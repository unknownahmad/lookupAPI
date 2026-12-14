import unittest
from unittest.mock import MagicMock, patch

import requests

from functions import api_directory


class TestAPIDirectory(unittest.TestCase):
    def setUp(self):
        api_directory.cached_apis = None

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
        mock_response = MagicMock()
        mock_response.json.return_value = payload
        mock_response.raise_for_status.return_value = None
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

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_handles_non_dict_payload(self, mock_get):
        mock_response = MagicMock()
        mock_response.json.return_value = ["unexpected", "list"]
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])

    @patch("functions.api_directory.requests.get")
    def test_get_api_directory_handles_invalid_json_and_request_error(self, mock_get):
        bad_json_response = MagicMock()
        bad_json_response.raise_for_status.return_value = None
        bad_json_response.json.side_effect = ValueError("Invalid JSON")
        mock_get.return_value = bad_json_response

        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])

        mock_get.side_effect = requests.exceptions.RequestException("Network failure")
        self.assertEqual(api_directory.get_api_directory(force_refresh=True), [])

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
        spec_response = MagicMock()
        spec_response.raise_for_status.return_value = None
        spec_response.json.return_value = {
            "servers": [{"url": "https://api.example.com/v1"}],
            "externalDocs": {"url": "https://docs.example.com"},
            "info": {"title": "Example API", "version": "1.2", "description": "Test spec"},
            "paths": {"/health": {"get": {"summary": "Health check"}}},
        }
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
        bad_spec_response = MagicMock()
        bad_spec_response.raise_for_status.return_value = None
        bad_spec_response.json.return_value = ["invalid"]
        mock_get.return_value = bad_spec_response
        self.assertIsNone(api_directory.get_api_details(api_entry))


if __name__ == "__main__":
    unittest.main()
