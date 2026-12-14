import unittest

from functions.validators import (
    is_valid_url,
    validate_request_headers,
    validate_request_url,
)


class TestURLValidation(unittest.TestCase):
    def test_valid_http_and_https_urls(self):
        valid_urls = [
            "http://example.com",
            "https://api.open-meteo.com/v1/forecast?latitude=52.52",
            "http://localhost:8000/health",
            "http://127.0.0.1:8080/items",
            "https://example.com:443/v1#top",
        ]
        for url in valid_urls:
            with self.subTest(url=url):
                self.assertTrue(is_valid_url(url))
                ok, result = validate_request_url(f"  {url}  ")
                self.assertTrue(ok)
                self.assertEqual(result, url)

    def test_invalid_url_formats(self):
        invalid_urls = [
            "",
            "   ",
            None,
            "example.com",
            "ftp://example.com",
            "javascript:alert(1)",
            "https://example.com/a b",
            "https://",
            "https://-bad.example",
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url)
                self.assertFalse(ok)
                self.assertTrue(error_msg)

    def test_invalid_url_ports(self):
        invalid_port_urls = [
            "http://example.com:0",
            "http://example.com:65536",
            "http://example.com:70000",
            "http://example.com:abc",
        ]
        for url in invalid_port_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url)
                self.assertFalse(ok)
                self.assertTrue(error_msg)


class TestHeaderValidation(unittest.TestCase):
    def test_valid_headers_and_whitespace_keys(self):
        headers = {
            "Accept": "application/json",
            "User-Agent": "LOOKUPAPI/1.0",
            " X-Custom-Token_1 ": "abc-123",
            "   ": "ignored",
            "": "also-ignored",
        }
        ok, cleaned, err = validate_request_headers(headers)
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(
            cleaned,
            {
                "Accept": "application/json",
                "User-Agent": "LOOKUPAPI/1.0",
                "X-Custom-Token_1": "abc-123",
            },
        )

    def test_non_dict_headers_returns_empty_valid(self):
        ok, cleaned, err = validate_request_headers(None)
        self.assertTrue(ok)
        self.assertEqual(cleaned, {})
        self.assertEqual(err, "")

    def test_invalid_header_names_rejected(self):
        invalid_names = [
            "Bad Header",
            "X:Injected",
            "Accept/Type",
        ]
        for name in invalid_names:
            with self.subTest(name=name):
                ok, cleaned, err = validate_request_headers({name: "value"})
                self.assertFalse(ok)
                self.assertEqual(cleaned, {})
                self.assertIn("Invalid header name", err)

    def test_header_values_with_newlines_rejected(self):
        newline_values = [
            {"X-Test": "ok\r\nInjected: 1"},
            {"X-Test": "line1\nline2"},
            {"X-Test": "line1\rline2"},
        ]
        for headers in newline_values:
            with self.subTest(headers=headers):
                ok, cleaned, err = validate_request_headers(headers)
                self.assertFalse(ok)
                self.assertEqual(cleaned, {})
                self.assertIn("newline characters", err)

    def test_header_names_with_embedded_newlines_rejected(self):
        ok, cleaned, err = validate_request_headers({"X-Test\r\nBad": "value"})
        self.assertFalse(ok)
        self.assertEqual(cleaned, {})
        self.assertIn("newline characters", err)


if __name__ == "__main__":
    unittest.main()
