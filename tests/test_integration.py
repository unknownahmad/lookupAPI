import json
import os
import queue
import socket
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

import pymysql

from functions import api_tester, catalogue, database, utils
from ui import api_tester_panel, response_panel, window

PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]


class _FakeWidget:
    def __init__(self, exists=True, value=""):
        self.exists = exists
        self.value = value
        self.text = ""
        self.state = None
        self.fg_color = None
        self.text_color = None
        self.content = ""
        self.after_calls = []
        self.packed = False

    def winfo_exists(self):
        return self.exists

    def configure(self, **kwargs):
        if "text" in kwargs:
            self.text = kwargs["text"]
        if "state" in kwargs:
            self.state = kwargs["state"]
        if "fg_color" in kwargs:
            self.fg_color = kwargs["fg_color"]
        if "text_color" in kwargs:
            self.text_color = kwargs["text_color"]

    def delete(self, _start, _end):
        self.content = ""

    def insert(self, _index, text):
        self.content += text

    def pack(self, **_kwargs):
        self.packed = True

    def pack_forget(self):
        self.packed = False

    def after(self, delay_ms, callback):
        self.after_calls.append((delay_ms, callback))

    def get(self):
        return self.value

    def winfo_children(self):
        return []


def _make_response_ui(exists=True):
    return {
        "send_btn": _FakeWidget(exists=exists),
        "status_badge": _FakeWidget(exists=exists),
        "time_label": _FakeWidget(exists=exists),
        "format_label": _FakeWidget(exists=exists),
        "error_label": _FakeWidget(exists=exists),
        "response_box": _FakeWidget(exists=exists),
        "status_label": _FakeWidget(exists=exists),
    }


def _make_stream_response(status_code=200, reason="OK", url="", headers=None, payload_obj=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.reason = reason
    resp.url = url
    resp.headers = headers if headers is not None else {}
    resp.encoding = "utf-8"
    resp.raise_for_status.return_value = None
    if payload_obj is not None:
        raw_bytes = json.dumps(payload_obj).encode("utf-8")
    else:
        raw_bytes = text.encode("utf-8") if text else b""
    resp.iter_content.return_value = [raw_bytes] if raw_bytes else []
    return resp


class _InMemoryDBConnection:
    """Minimal in-memory fake MySQL connection for cross-module database integration tests."""

    def __init__(self, rows_store):
        self._store = rows_store
        self.open = True

    def cursor(self):
        return _InMemoryDBCursor(self._store)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.open = False


class _InMemoryDBCursor:
    def __init__(self, rows_store):
        self._store = rows_store
        self._last_results = []
        self.rowcount = 0

    def execute(self, query, params=None):
        sql = " ".join(query.strip().split()).upper()
        if sql.startswith("INSERT INTO APIS"):
            name, category, description, endpoint_url, doc_url, method, requires_auth = params
            if any(row["name"].lower() == name.lower() for row in self._store):
                raise pymysql.IntegrityError(1062, f"Duplicate entry '{name}'")
            next_id = max((row["api_id"] for row in self._store), default=0) + 1
            self._store.append(
                {
                    "api_id": next_id,
                    "name": name,
                    "category": category,
                    "description": description,
                    "endpoint_url": endpoint_url,
                    "documentation_url": doc_url,
                    "http_method": method,
                    "requires_auth": requires_auth,
                }
            )
            self.rowcount = 1
        elif sql.startswith("SELECT * FROM APIS"):
            self._last_results = [dict(row) for row in self._store]
            self.rowcount = len(self._last_results)
        elif sql.startswith("DELETE FROM APIS WHERE API_ID = %S"):
            target_id = params[0]
            before = len(self._store)
            self._store[:] = [row for row in self._store if row["api_id"] != target_id]
            self.rowcount = before - len(self._store)

    def fetchall(self):
        return list(self._last_results)

    def close(self):
        pass


class TestIntegrationWorkflows(unittest.TestCase):
    @patch("ui.window.render_discover_details")
    @patch("functions.database.save_activity", return_value=True)
    @patch("functions.database.connect_database")
    @patch("functions.api_directory.requests.get")
    @patch("functions.validators.socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
    def test_discover_details_save_fetch_and_remove_pipeline(
        self,
        _mock_dns,
        mock_get,
        mock_connect_db,
        mock_save_activity,
        mock_render_details,
    ):
        rows_store = []
        mock_connect_db.side_effect = lambda: _InMemoryDBConnection(rows_store)

        mock_get.return_value = _make_stream_response(
            status_code=200,
            url="https://api.example.com/openapi.json",
            headers={"Content-Type": "application/json"},
            payload_obj={
                "servers": [{"url": "https://api.example.com/v2"}],
                "externalDocs": {"url": "https://docs.example.com"},
                "info": {
                    "title": "Example Public API",
                    "version": "2.0",
                    "description": "Integration test spec",
                },
                "paths": {"/widgets": {"get": {"summary": "List widgets"}}},
            },
        )

        api_entry = {
            "name": "Example Public API",
            "provider": "example.com",
            "version": "1.0",
            "specification_url": "https://api.example.com/openapi.json",
        }
        state = {
            "directory": [api_entry],
            "selected_api": None,
            "active_section": "discover",
            "discover_session_id": 1,
            "directory_request_id": 1,
            "details_request_id": 1,
        }
        widgets = {
            "search_entry": _FakeWidget(),
            "count_label": _FakeWidget(),
            "list_frame": _FakeWidget(),
            "details_frame": _FakeWidget(),
            "status_label": _FakeWidget(),
        }

        result_queue = queue.Queue()
        worker = threading.Thread(
            target=window.discover_details_worker,
            args=(api_entry, result_queue),
            daemon=True,
        )
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())

        window.poll_discover_details(result_queue, 1, 1, api_entry, state, widgets)
        self.assertEqual(state["selected_api"]["base_url"], "https://api.example.com/v2")
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_SUCCESS)
        mock_render_details.assert_called_once()

        # Save through handle_save_api -> save_API_result -> SavedAPI -> in-memory DB.
        window.handle_save_api(state, widgets)
        self.assertEqual(widgets["status_label"].text, "API saved successfully")
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_SUCCESS)
        mock_save_activity.assert_called_with("Example Public API", "Saved", "N/A")

        # Duplicate save is detected directly from the unique constraint.
        window.handle_save_api(state, widgets)
        self.assertEqual(widgets["status_label"].text, "This API is already saved")
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_WARNING)

        # Fetch verifies base_url mapped to endpoint_url end-to-end.
        fetched = database.fetch_saved_APIs_result()
        self.assertTrue(fetched["ok"])
        self.assertEqual(fetched["status"], "success")
        self.assertEqual(len(fetched["data"]), 1)
        saved_item = fetched["data"][0]
        self.assertEqual(saved_item["name"], "Example Public API")
        self.assertEqual(saved_item["endpoint_url"], "https://api.example.com/v2")
        self.assertEqual(saved_item["documentation_url"], "https://docs.example.com")

        # Remove verifies deletion and activity logging.
        removed = database.remove_saved_API_result(saved_item["api_id"])
        self.assertTrue(removed["ok"])
        self.assertEqual(removed["status"], "success")
        mock_save_activity.assert_called_with("Example Public API", "Removed", "N/A")

        after_delete = database.fetch_saved_APIs_result()
        self.assertTrue(after_delete["ok"])
        self.assertEqual(after_delete["status"], "empty")
        self.assertEqual(after_delete["data"], [])

    @patch("functions.api_tester.requests.get")
    @patch("functions.validators.socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
    def test_verified_catalogue_to_tester_and_response_panel(self, _mock_dns, mock_get):
        apis = catalogue.load_verified_free_apis()
        self.assertGreater(len(apis), 0)
        grouped = catalogue.group_apis_by_category(apis)
        self.assertGreater(len(grouped), 0)

        first_cat = next(iter(grouped))
        sample_api = grouped[first_cat][0]
        req = api_tester.build_default_request(sample_api)
        self.assertEqual(req["method"], "GET")
        self.assertTrue(req["url"].startswith(("http://", "https://")))

        mock_get.return_value = _make_stream_response(
            status_code=200,
            reason="OK",
            url=req["url"],
            headers={"Content-Type": "application/json"},
            payload_obj={"ok": True, "source": "integration"},
        )

        result = api_tester.send_api_request(
            req["method"],
            req["url"],
            params=req["params"],
            headers=req["headers"],
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["is_json"])

        tester_state = {"method": "GET"}
        ui_refs = _make_response_ui()
        response_panel.update_response_card(result, tester_state, ui_refs)

        self.assertEqual(ui_refs["status_badge"].text, "  HTTP 200 OK  ")
        self.assertEqual(ui_refs["format_label"].text, "  JSON  ")
        self.assertIn('"source": "integration"', ui_refs["response_box"].content)
        self.assertEqual(ui_refs["send_btn"].state, "normal")
        self.assertEqual(ui_refs["send_btn"].text, "Send Request")
        self.assertEqual(ui_refs["status_label"].text_color, response_panel.COLOR_SUCCESS)

    @patch("functions.api_tester.requests.get")
    @patch("functions.validators.socket.getaddrinfo")
    def test_dns_resolved_private_ip_redirect_rejected_and_rendered(self, mock_dns, mock_get):
        def _fake_resolve(host, _port, type=socket.SOCK_STREAM):
            if host == "internal.partner.example":
                return PRIVATE_ADDRINFO
            return PUBLIC_ADDRINFO

        mock_dns.side_effect = _fake_resolve
        redirect_resp = _make_stream_response(
            status_code=302,
            reason="Found",
            url="https://api.example.com/start",
            headers={"Location": "https://internal.partner.example/secret"},
        )
        mock_get.return_value = redirect_resp

        result = api_tester.send_get_request("https://api.example.com/start")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "Unsafe Redirect")
        mock_get.assert_called_once()
        redirect_resp.close.assert_called_once()

        ui_refs = _make_response_ui()
        response_panel.update_response_card(result, {"method": "GET"}, ui_refs)
        self.assertEqual(ui_refs["status_badge"].text, "  Unsafe Redirect  ")
        self.assertTrue(ui_refs["error_label"].packed)
        self.assertEqual(ui_refs["status_label"].text_color, response_panel.COLOR_ERROR)

    @patch("ui.api_tester_panel.send_api_request")
    def test_api_tester_worker_success_exception_recovery_stale_and_destroyed(
        self, mock_send
    ):
        # 1. Success path
        success_result = {
            "ok": True,
            "method": "GET",
            "status_code": 200,
            "reason": "OK",
            "response_time_ms": 12.3,
            "is_json": True,
            "body": '{"status": "ok"}',
            "error": "",
            "rate_limited": False,
            "final_url": "https://api.example.com/ok",
        }
        mock_send.return_value = success_result

        tester_state = {"method": "GET", "request_id": 1, "in_flight": True, "last_result": None}
        ui_refs = _make_response_ui()
        q_ok = queue.Queue()
        t_ok = threading.Thread(
            target=api_tester_panel.request_worker,
            args=("https://api.example.com/ok", None, None, q_ok),
            daemon=True,
        )
        t_ok.start()
        t_ok.join(timeout=2)
        self.assertFalse(t_ok.is_alive())

        api_tester_panel.poll_test_response(q_ok, 1, tester_state, ui_refs)
        self.assertFalse(tester_state["in_flight"])
        self.assertEqual(tester_state["last_result"], success_result)
        self.assertEqual(ui_refs["send_btn"].state, "normal")
        self.assertEqual(ui_refs["send_btn"].text, "Send Request")

        # 2. Unexpected worker exception resets in_flight and re-enables Send button.
        mock_send.side_effect = RuntimeError("Unexpected boom")
        tester_state["request_id"] = 2
        tester_state["in_flight"] = True
        ui_refs["send_btn"].configure(state="disabled", text="Sending...")
        q_err = queue.Queue()
        t_err = threading.Thread(
            target=api_tester_panel.request_worker,
            args=("https://api.example.com/boom", None, None, q_err),
            daemon=True,
        )
        t_err.start()
        t_err.join(timeout=2)
        self.assertFalse(t_err.is_alive())

        api_tester_panel.poll_test_response(q_err, 2, tester_state, ui_refs)
        self.assertFalse(tester_state["in_flight"])
        self.assertFalse(tester_state["last_result"]["ok"])
        self.assertEqual(tester_state["last_result"]["reason"], "Request Error")
        self.assertIn("Unexpected error", tester_state["last_result"]["error"])
        self.assertEqual(ui_refs["send_btn"].state, "normal")
        self.assertEqual(ui_refs["send_btn"].text, "Send Request")

        # 3. Stale request ID is ignored and does not reset in_flight for the newer request.
        tester_state["request_id"] = 5
        tester_state["in_flight"] = True
        stale_q = queue.Queue()
        stale_q.put(success_result)
        api_tester_panel.poll_test_response(stale_q, 4, tester_state, ui_refs)
        self.assertTrue(tester_state["in_flight"])
        self.assertNotEqual(tester_state["last_result"], success_result)

        # 4. Destroyed widget stops polling without calling after().
        destroyed_ui = _make_response_ui(exists=False)
        destroyed_state = {"method": "GET", "request_id": 1, "in_flight": True, "last_result": None}
        api_tester_panel.poll_test_response(queue.Queue(), 1, destroyed_state, destroyed_ui)
        self.assertEqual(destroyed_ui["response_box"].after_calls, [])

    def test_response_panel_renders_http_errors_and_specific_security_reasons(self):
        security_reasons = (
            "Unsafe Redirect",
            "Redirect Loop",
            "Too Many Redirects",
            "Redirect Error",
            "Response Too Large",
            "Unexpected Response",
        )
        for reason in security_reasons:
            with self.subTest(reason=reason):
                ui_refs = _make_response_ui()
                result = {
                    "ok": False,
                    "method": "GET",
                    "status_code": None,
                    "reason": reason,
                    "response_time_ms": 5.0,
                    "is_json": False,
                    "body": "",
                    "error": f"{reason} occurred",
                    "rate_limited": False,
                }
                response_panel.update_response_card(result, {"method": "GET"}, ui_refs)
                self.assertEqual(ui_refs["status_badge"].text, f"  {reason}  ")
                self.assertEqual(ui_refs["status_label"].text_color, response_panel.COLOR_ERROR)

        # HTTP 404
        ui_404 = _make_response_ui()
        response_panel.update_response_card(
            {
                "ok": False,
                "method": "GET",
                "status_code": 404,
                "reason": "Not Found",
                "response_time_ms": 18.2,
                "is_json": True,
                "body": '{"error": "missing"}',
                "error": "HTTP 404 Not Found",
                "rate_limited": False,
            },
            {"method": "GET"},
            ui_404,
        )
        self.assertEqual(ui_404["status_badge"].text, "  HTTP 404 Not Found  ")
        self.assertEqual(ui_404["format_label"].text, "  JSON  ")

        # HTTP 429 rate limited
        ui_429 = _make_response_ui()
        response_panel.update_response_card(
            {
                "ok": False,
                "method": "GET",
                "status_code": 429,
                "reason": "Too Many Requests",
                "response_time_ms": 22.0,
                "is_json": False,
                "body": "Slow down",
                "error": "Rate limit exceeded",
                "rate_limited": True,
            },
            {"method": "GET"},
            ui_429,
        )
        self.assertEqual(ui_429["status_badge"].text, "  HTTP 429 Too Many Requests  ")
        self.assertEqual(ui_429["status_label"].text_color, response_panel.COLOR_WARNING)

    def test_activity_log_persistence_and_oserror_handling(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            log_path = os.path.join(tmp_dir, "activity_log.txt")
            self.assertEqual(utils.get_activity(file_path=log_path), [])

            self.assertTrue(utils.save_activity("Open-Meteo", "Saved", "N/A", file_path=log_path))
            self.assertTrue(utils.save_activity("GitHub API", "Tested", "200", file_path=log_path))

            lines = utils.get_activity(file_path=log_path)
            self.assertEqual(len(lines), 2)
            self.assertIn("Open-Meteo | Saved | N/A", lines[0])
            self.assertIn("GitHub API | Tested | 200", lines[1])

            with patch("builtins.open", side_effect=OSError("Permission denied")):
                self.assertFalse(utils.save_activity("Fail API", "Saved", "N/A", file_path=log_path))
                self.assertEqual(utils.get_activity(file_path=log_path), [])


if __name__ == "__main__":
    unittest.main()
