import json
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import requests

from functions.api_tester import format_response_body, send_api_request, send_get_request

PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def _make_stream_response(
    status_code=200,
    reason="OK",
    url="https://api.example.com/items",
    headers=None,
    text="",
    chunks=None,
    encoding="utf-8",
):
    resp = MagicMock()
    resp.status_code = status_code
    resp.reason = reason
    resp.url = url
    resp.headers = headers if headers is not None else {}
    resp.encoding = encoding
    if chunks is not None:
        resp.iter_content.return_value = chunks
    else:
        resp.iter_content.return_value = [text.encode("utf-8")] if text else []
    return resp


class TestAPITester(unittest.TestCase):
    def setUp(self):
        dns_patcher = patch("functions.validators.socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
        self.mock_getaddrinfo = dns_patcher.start()
        self.addCleanup(dns_patcher.stop)

    @patch("functions.api_tester.requests.get")
    def test_successful_http_get_json_response(self, mock_get):
        mock_response = _make_stream_response(
            status_code=200,
            reason="OK",
            url="https://api.example.com/items?limit=5",
            headers={"Content-Type": "application/json; charset=utf-8"},
            text='{"items": [1, 2], "count": 2}',
        )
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
            allow_redirects=False,
            stream=True,
        )
        mock_response.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_http_error_responses(self, mock_get):
        error_response = _make_stream_response(
            status_code=404,
            reason="Not Found",
            url="https://api.example.com/missing",
            headers={"Content-Type": "application/json"},
            text='{"detail": "Not found"}',
        )
        mock_get.return_value = error_response

        result_404 = send_get_request("https://api.example.com/missing")
        self.assertFalse(result_404["ok"])
        self.assertEqual(result_404["status_code"], 404)
        self.assertFalse(result_404["rate_limited"])
        self.assertIn("HTTP 404 Not Found", result_404["error"])

        rate_limit_response = _make_stream_response(
            status_code=429,
            reason="Too Many Requests",
            url="https://api.example.com/items",
            headers={"Content-Type": "text/plain", "Retry-After": "30"},
            text="Slow down",
        )
        mock_get.return_value = rate_limit_response

        result_429 = send_get_request("https://api.example.com/items")
        self.assertFalse(result_429["ok"])
        self.assertEqual(result_429["status_code"], 429)
        self.assertTrue(result_429["rate_limited"])
        self.assertIn("Retry after 30s.", result_429["error"])

    @patch("functions.api_tester.requests.get")
    def test_timeout_and_connection_error_handling(self, mock_get):
        mock_get.side_effect = requests.exceptions.Timeout("Read timed out")

        result = send_get_request("https://api.example.com/slow", timeout=5)

        self.assertFalse(result["ok"])
        self.assertIsNone(result["status_code"])
        self.assertEqual(result["reason"], "Timeout")
        self.assertIn("timed out after 5 seconds", result["error"])
        self.assertEqual(result["final_url"], "https://api.example.com/slow")

        mock_get.side_effect = requests.exceptions.ConnectionError("Connection refused")
        conn_result = send_get_request("https://api.example.com/down")
        self.assertFalse(conn_result["ok"])
        self.assertEqual(conn_result["reason"], "Connection Error")
        self.assertIn("Connection failed", conn_result["error"])

    @patch("functions.api_tester.requests.get")
    def test_invalid_and_unsafe_url_rejection(self, mock_get):
        bad_urls = (
            "not-a-valid-url",
            "ftp://example.com/file",
            "",
            "http://127.0.0.1:8080/admin",
            "http://169.254.169.254/latest/meta-data/",
            "https://user:pass@api.example.com/v1",
        )
        for bad_url in bad_urls:
            with self.subTest(url=bad_url):
                result = send_get_request(bad_url)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])

        mock_get.assert_not_called()

    @patch("functions.api_tester.requests.get")
    def test_invalid_http_method_and_timeout_rejection(self, mock_get):
        for method in ("POST", "DELETE", "put"):
            with self.subTest(method=method):
                result = send_api_request(method, "https://api.example.com/items")
                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], "Unsupported Method")
                self.assertIn("Only GET requests are supported", result["error"])

        for bad_timeout in (0, -5, True, float("nan"), float("inf"), "10"):
            with self.subTest(timeout=bad_timeout):
                result = send_get_request("https://api.example.com/items", timeout=bad_timeout)
                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], "Invalid Timeout")

        mock_get.assert_not_called()

    @patch("functions.api_tester.requests.get")
    def test_cross_origin_redirect_keeps_only_safe_allowlisted_headers(self, mock_get):
        redirect_resp = _make_stream_response(
            status_code=302,
            reason="Found",
            url="https://api.example.com/old",
            headers={"Location": "https://cdn.other-example.com/new"},
        )
        final_resp = _make_stream_response(
            status_code=200,
            reason="OK",
            url="https://cdn.other-example.com/new",
            headers={"Content-Type": "application/json"},
            text='{"status": "redirected"}',
        )
        mock_get.side_effect = [redirect_resp, final_resp]

        result = send_get_request(
            "https://api.example.com/old",
            params={"page": 1},
            headers={
                "Accept": "application/json",
                "User-Agent": "LOOKUPAPI/1.0",
                "Authorization": "Bearer secret-token",
                "Cookie": "session=abc",
                "X-RapidAPI-Key": "rapidapi-secret",
                "X-Custom-Auth": "custom-secret",
            },
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(result["final_url"], "https://cdn.other-example.com/new")
        self.assertEqual(mock_get.call_count, 2)

        first_call = mock_get.call_args_list[0]
        self.assertEqual(first_call.args[0], "https://api.example.com/old")
        self.assertEqual(first_call.kwargs["params"], {"page": "1"})
        self.assertIn("X-RapidAPI-Key", first_call.kwargs["headers"])
        self.assertIn("X-Custom-Auth", first_call.kwargs["headers"])

        second_call = mock_get.call_args_list[1]
        self.assertEqual(second_call.args[0], "https://cdn.other-example.com/new")
        self.assertIsNone(second_call.kwargs["params"])
        self.assertEqual(
            second_call.kwargs["headers"],
            {"Accept": "application/json", "User-Agent": "LOOKUPAPI/1.0"},
        )
        redirect_resp.close.assert_called_once()
        final_resp.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_same_origin_redirect_preserves_custom_and_auth_headers(self, mock_get):
        redirect_resp = _make_stream_response(
            status_code=301,
            reason="Moved Permanently",
            url="https://api.example.com/v1",
            headers={"Location": "/v2"},
        )
        final_resp = _make_stream_response(
            status_code=200,
            reason="OK",
            url="https://api.example.com/v2",
            headers={"Content-Type": "text/plain"},
            text="ok",
        )
        mock_get.side_effect = [redirect_resp, final_resp]

        request_headers = {
            "Accept": "application/json",
            "User-Agent": "LOOKUPAPI/1.0",
            "Authorization": "Bearer token",
            "X-RapidAPI-Key": "rapidapi-secret",
            "X-Custom-Auth": "custom-secret",
            "Cookie": "session=abc",
        }
        result = send_get_request("https://api.example.com/v1", headers=request_headers)

        self.assertTrue(result["ok"])
        second_call = mock_get.call_args_list[1]
        self.assertEqual(second_call.args[0], "https://api.example.com/v2")
        self.assertEqual(second_call.kwargs["headers"], request_headers)

    @patch("functions.api_tester.requests.get")
    def test_unsafe_redirect_destinations_blocked(self, mock_get):
        unsafe_targets = [
            "http://127.0.0.1/admin",
            "http://localhost:8000/internal",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/secret",
        ]
        for target in unsafe_targets:
            with self.subTest(target=target):
                mock_get.reset_mock()
                redirect_resp = _make_stream_response(
                    status_code=302,
                    reason="Found",
                    url="https://api.example.com/start",
                    headers={"Location": target},
                )
                mock_get.return_value = redirect_resp

                result = send_get_request("https://api.example.com/start")

                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], "Unsafe Redirect")
                self.assertIn("Blocked unsafe redirect destination", result["error"])
                mock_get.assert_called_once()
                redirect_resp.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_redirect_loop_limit_and_missing_location_blocked(self, mock_get):
        loop_a = _make_stream_response(
            status_code=302,
            url="https://api.example.com/a",
            headers={"Location": "https://api.example.com/b"},
        )
        loop_b = _make_stream_response(
            status_code=302,
            url="https://api.example.com/b",
            headers={"Location": "https://api.example.com/a"},
        )
        mock_get.side_effect = [loop_a, loop_b]

        loop_result = send_get_request("https://api.example.com/a")
        self.assertFalse(loop_result["ok"])
        self.assertEqual(loop_result["reason"], "Redirect Loop")

        hops = [
            _make_stream_response(
                status_code=302,
                url=f"https://api.example.com/step{i}",
                headers={"Location": f"https://api.example.com/step{i + 1}"},
            )
            for i in range(6)
        ]
        mock_get.side_effect = hops
        limit_result = send_get_request("https://api.example.com/step0")
        self.assertFalse(limit_result["ok"])
        self.assertEqual(limit_result["reason"], "Too Many Redirects")

        missing_loc = _make_stream_response(
            status_code=302,
            url="https://api.example.com/noloc",
            headers={},
        )
        mock_get.side_effect = None
        mock_get.return_value = missing_loc
        missing_result = send_get_request("https://api.example.com/noloc")
        self.assertFalse(missing_result["ok"])
        self.assertEqual(missing_result["reason"], "Redirect Error")

    @patch("functions.api_tester.requests.get")
    def test_response_within_download_limit_succeeds(self, mock_get):
        payload = '{"message": "within limit"}'
        resp = _make_stream_response(
            status_code=200,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            chunks=[b'{"message": ', b'"within limit"}'],
        )
        mock_get.return_value = resp

        result = send_get_request("https://api.example.com/small", max_response_bytes=128)

        self.assertTrue(result["ok"])
        self.assertTrue(result["is_json"])
        self.assertEqual(json.loads(result["body"]), {"message": "within limit"})
        resp.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_response_exceeding_content_length_rejected_and_closed(self, mock_get):
        resp = _make_stream_response(
            status_code=200,
            headers={"Content-Type": "application/json", "Content-Length": "500"},
            chunks=[b"should not be read"],
        )
        mock_get.return_value = resp

        result = send_get_request("https://api.example.com/huge-header", max_response_bytes=100)

        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "Response Too Large")
        self.assertIn("100 bytes", result["error"])
        resp.iter_content.assert_not_called()
        resp.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_response_exceeding_limit_without_or_with_misleading_content_length(self, mock_get):
        consumed = []

        def stream_chunks():
            for idx, chunk in enumerate((b"A" * 40, b"B" * 40, b"C" * 40)):
                consumed.append(idx)
                yield chunk

        no_cl_resp = _make_stream_response(
            status_code=200,
            headers={"Content-Type": "text/plain"},
            chunks=stream_chunks(),
        )
        mock_get.return_value = no_cl_resp

        result_no_cl = send_get_request("https://api.example.com/stream", max_response_bytes=60)
        self.assertFalse(result_no_cl["ok"])
        self.assertEqual(result_no_cl["reason"], "Response Too Large")
        self.assertEqual(consumed, [0, 1])
        no_cl_resp.close.assert_called_once()

        # Misleadingly small Content-Length (e.g., lied header or compressed payload expanding past cap).
        misleading_resp = _make_stream_response(
            status_code=200,
            headers={"Content-Type": "application/json", "Content-Length": "10"},
            chunks=[b'{"data": "' + b"x" * 100 + b'"}'],
        )
        mock_get.return_value = misleading_resp

        result_misleading = send_get_request("https://api.example.com/gzip-bomb", max_response_bytes=60)
        self.assertFalse(result_misleading["ok"])
        self.assertEqual(result_misleading["reason"], "Response Too Large")
        misleading_resp.close.assert_called_once()

    @patch("functions.api_tester.requests.get")
    def test_unexpected_malformed_response_handled(self, mock_get):
        mock_get.return_value = SimpleNamespace(status_code=None)

        result = send_get_request("https://api.example.com/broken")

        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "Request Error")
        self.assertIn("unexpected HTTP response", result["error"])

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
