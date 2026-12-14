import socket
import unittest
from unittest.mock import patch

from functions.validators import (
    is_valid_url,
    validate_request_headers,
    validate_request_url,
)


def _fake_addrinfo(ip_addresses):
    if isinstance(ip_addresses, str):
        ip_addresses = [ip_addresses]
    results = []
    for ip_addr in ip_addresses:
        family = socket.AF_INET6 if ":" in ip_addr else socket.AF_INET
        sockaddr = (ip_addr, 443, 0, 0) if family == socket.AF_INET6 else (ip_addr, 443)
        results.append((family, socket.SOCK_STREAM, 6, "", sockaddr))
    return results


class TestURLValidation(unittest.TestCase):
    @patch("functions.validators.socket.getaddrinfo", return_value=_fake_addrinfo("93.184.216.34"))
    def test_valid_http_and_https_public_urls(self, _mock_getaddrinfo):
        valid_urls = [
            "http://example.com",
            "https://api.open-meteo.com/v1/forecast?latitude=52.52",
            "https://93.184.216.34:8443/items",
            "https://[2606:2800:220:1:248:1893:25c8:1946]/v1#top",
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
            "https://example.com/\r\n",
            "https://",
            "https://-bad.example",
            "http://intranet/api",
            "http://0177.0.0.1/admin",
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url, resolve_dns=False)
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
                ok, error_msg = validate_request_url(url, resolve_dns=False)
                self.assertFalse(ok)
                self.assertIn("port", error_msg.lower())

    def test_urls_with_embedded_credentials_rejected(self):
        credential_urls = [
            "https://user:pass@api.example.com/v1",
            "https://token@api.example.com/v1",
            "http://admin:@93.184.216.34/items",
        ]
        for url in credential_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url, resolve_dns=False)
                self.assertFalse(ok)
                self.assertIn("credentials", error_msg.lower())

    def test_localhost_and_loopback_urls_rejected(self):
        local_urls = [
            "http://localhost:8000/health",
            "http://localhost./api",
            "http://sub.localhost/api",
            "http://localhost.localdomain/api",
            "http://ip6-localhost/api",
            "http://service.local/api",
            "http://127.0.0.1:8080/items",
            "http://127.0.1.1/items",
        ]
        for url in local_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url, resolve_dns=False)
                self.assertFalse(ok)
                self.assertTrue(error_msg)

    def test_private_link_local_and_reserved_ipv4_rejected(self):
        non_public_ipv4_urls = [
            "http://10.0.0.1/internal",
            "http://172.16.0.1/internal",
            "http://192.168.1.1/router",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.64.0.1/cgnat",
            "http://0.0.0.0/status",
            "http://224.0.0.1/multicast",
        ]
        for url in non_public_ipv4_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url, resolve_dns=False)
                self.assertFalse(ok)
                self.assertIn("non-public", error_msg.lower())

    def test_ipv6_non_public_rejected_and_public_accepted(self):
        non_public_ipv6_urls = [
            "http://[::1]:8000/health",
            "http://[fc00::1]/internal",
            "http://[fd12:3456:789a::1]/internal",
            "http://[fe80::1]/link-local",
            "http://[::ffff:127.0.0.1]/mapped-loopback",
            "http://[::ffff:10.0.0.1]/mapped-private",
        ]
        for url in non_public_ipv6_urls:
            with self.subTest(url=url):
                self.assertFalse(is_valid_url(url))
                ok, error_msg = validate_request_url(url, resolve_dns=False)
                self.assertFalse(ok)
                self.assertIn("non-public", error_msg.lower())

        public_ipv6 = "https://[2606:2800:220:1:248:1893:25c8:1946]/v1"
        self.assertTrue(is_valid_url(public_ipv6))
        ok, cleaned = validate_request_url(public_ipv6, resolve_dns=False)
        self.assertTrue(ok)
        self.assertEqual(cleaned, public_ipv6)

    @patch("functions.validators.socket.getaddrinfo")
    def test_dns_resolution_blocks_private_mixed_and_unresolvable_hosts(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = _fake_addrinfo("127.0.0.1")
        ok, err = validate_request_url("https://rebind.example.com/api")
        self.assertFalse(ok)
        self.assertIn("non-public", err.lower())

        mock_getaddrinfo.return_value = _fake_addrinfo(["93.184.216.34", "169.254.169.254"])
        ok, err = validate_request_url("https://dual.example.com/api")
        self.assertFalse(ok)
        self.assertIn("non-public", err.lower())

        mock_getaddrinfo.return_value = _fake_addrinfo("::1")
        ok, err = validate_request_url("https://v6local.example.com/api")
        self.assertFalse(ok)
        self.assertIn("non-public", err.lower())

        mock_getaddrinfo.side_effect = socket.gaierror("Name or service not known")
        ok, err = validate_request_url("https://missing.example.com/api")
        self.assertFalse(ok)
        self.assertIn("resolve", err.lower())

        mock_getaddrinfo.side_effect = None
        mock_getaddrinfo.return_value = _fake_addrinfo("2606:2800:220:1:248:1893:25c8:1946")
        ok, cleaned = validate_request_url("https://ipv6-api.example.com/v1")
        self.assertTrue(ok)
        self.assertEqual(cleaned, "https://ipv6-api.example.com/v1")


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
            {"X-Test": "\nleading"},
            {"X-Test": "trailing\r\n"},
        ]
        for headers in newline_values:
            with self.subTest(headers=headers):
                ok, cleaned, err = validate_request_headers(headers)
                self.assertFalse(ok)
                self.assertEqual(cleaned, {})
                self.assertIn("newline characters", err)

    def test_header_names_with_leading_trailing_and_embedded_newlines_rejected(self):
        bad_header_names = [
            "\nX-Test",
            "\r\nX-Test",
            "X-Test\n",
            "X-Test\r\n",
            "X-Test\r",
            "X-Test\r\nBad",
            "\r\n",
        ]
        for name in bad_header_names:
            with self.subTest(name=repr(name)):
                ok, cleaned, err = validate_request_headers({name: "value"})
                self.assertFalse(ok)
                self.assertEqual(cleaned, {})
                self.assertIn("newline characters", err)


if __name__ == "__main__":
    unittest.main()
