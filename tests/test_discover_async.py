import queue
import threading
import unittest
from unittest.mock import MagicMock, patch

from ui import window


class _FakeWidget:
    def __init__(self, exists=True, value=""):
        self.exists = exists
        self.value = value
        self.text = ""
        self.text_color = None
        self.after_calls = []

    def winfo_exists(self):
        return self.exists

    def configure(self, **kwargs):
        if "text" in kwargs:
            self.text = kwargs["text"]
        if "text_color" in kwargs:
            self.text_color = kwargs["text_color"]

    def after(self, delay_ms, callback):
        self.after_calls.append((delay_ms, callback))

    def get(self):
        return self.value

    def winfo_children(self):
        return []


def _make_discover_state(session_id=1, directory_req_id=1, details_req_id=1):
    return {
        "directory": [],
        "selected_api": None,
        "nav_buttons": {},
        "active_section": "discover",
        "discover_session_id": session_id,
        "directory_request_id": directory_req_id,
        "details_request_id": details_req_id,
    }


def _make_discover_widgets(exists=True, query=""):
    return {
        "search_entry": _FakeWidget(exists=exists, value=query),
        "count_label": _FakeWidget(exists=exists),
        "list_frame": _FakeWidget(exists=exists),
        "details_frame": _FakeWidget(exists=exists),
        "status_label": _FakeWidget(exists=exists),
    }


class TestDiscoverAsyncWorkers(unittest.TestCase):
    @patch("ui.window.render_discover_list")
    @patch("ui.window.get_api_directory")
    def test_directory_worker_success_applies_results_via_queue(
        self, mock_get_dir, mock_render_list
    ):
        sample_apis = [
            {"name": "Weather API", "provider": "weather.example"},
            {"name": "GitHub REST API", "provider": "github.com"},
        ]
        mock_get_dir.return_value = sample_apis

        state = _make_discover_state(session_id=1, directory_req_id=1)
        widgets = _make_discover_widgets()
        result_queue = queue.Queue()

        worker = threading.Thread(
            target=window.discover_directory_worker,
            args=(result_queue,),
            daemon=True,
        )
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())

        window.poll_discover_directory(result_queue, 1, 1, state, widgets)

        self.assertEqual(state["directory"], sample_apis)
        self.assertIn("Catalog ready", widgets["status_label"].text)
        mock_render_list.assert_called_once_with(sample_apis, state, widgets)

    @patch("ui.window.render_discover_list")
    @patch("ui.window.get_api_directory")
    def test_directory_worker_failure_handles_empty_and_exception(
        self, mock_get_dir, mock_render_list
    ):
        mock_get_dir.return_value = []
        state = _make_discover_state(session_id=1, directory_req_id=1)
        widgets = _make_discover_widgets()
        widgets["count_label"].text = "Loading API directory..."
        q_empty = queue.Queue()

        worker = threading.Thread(target=window.discover_directory_worker, args=(q_empty,), daemon=True)
        worker.start()
        worker.join(timeout=2)

        window.poll_discover_directory(q_empty, 1, 1, state, widgets)
        self.assertEqual(state["directory"], [])
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_ERROR)
        self.assertIn("Could not load", widgets["status_label"].text)
        self.assertNotEqual(widgets["count_label"].text, "Loading API directory...")
        self.assertEqual(widgets["count_label"].text, "Could not load directory")
        mock_render_list.assert_called_once_with([], state, widgets)

        mock_render_list.reset_mock()
        mock_get_dir.side_effect = RuntimeError("Unexpected crash")
        q_err = queue.Queue()
        worker_err = threading.Thread(target=window.discover_directory_worker, args=(q_err,), daemon=True)
        worker_err.start()
        worker_err.join(timeout=2)

        payload = q_err.get_nowait()
        self.assertFalse(payload["ok"])
        self.assertIn("Please try again", payload["error"])

        q_err.put(payload)
        window.poll_discover_directory(q_err, 1, 1, state, widgets)
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_ERROR)
        self.assertEqual(widgets["count_label"].text, "Could not load directory")
        mock_render_list.assert_called_once_with([], state, widgets)

    @patch("ui.window.render_discover_details")
    @patch("ui.window.get_api_details")
    def test_details_worker_success_updates_selected_api(
        self, mock_get_details, mock_render_details
    ):
        api = {"name": "Example API", "provider": "example.com", "version": "1.0"}
        details = {
            "name": "Example API",
            "base_url": "https://api.example.com/v1",
            "endpoints": [{"method": "GET", "path": "/items", "summary": "List"}],
        }
        mock_get_details.return_value = details

        state = _make_discover_state(session_id=1, details_req_id=3)
        widgets = _make_discover_widgets()
        result_queue = queue.Queue()

        worker = threading.Thread(
            target=window.discover_details_worker,
            args=(api, result_queue),
            daemon=True,
        )
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())

        window.poll_discover_details(result_queue, 3, 1, api, state, widgets)

        self.assertIsNotNone(state["selected_api"])
        self.assertEqual(state["selected_api"]["base_url"], "https://api.example.com/v1")
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_SUCCESS)
        self.assertIn("1 endpoints", widgets["status_label"].text)
        mock_render_details.assert_called_once_with(widgets["details_frame"], api, details)

    @patch("ui.window.render_discover_details")
    @patch("ui.window.get_api_details")
    def test_details_worker_failure_preserves_basic_info_and_warning(
        self, mock_get_details, mock_render_details
    ):
        api = {"name": "Fallback API", "provider": "fallback.example", "version": "1.0"}
        mock_get_details.return_value = None

        state = _make_discover_state(session_id=1, details_req_id=1)
        widgets = _make_discover_widgets()
        q_none = queue.Queue()

        worker = threading.Thread(target=window.discover_details_worker, args=(api, q_none), daemon=True)
        worker.start()
        worker.join(timeout=2)

        window.poll_discover_details(q_none, 1, 1, api, state, widgets)
        self.assertEqual(state["selected_api"], api)
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_WARNING)
        self.assertIn("full specification unavailable", widgets["status_label"].text)
        mock_render_details.assert_called_once_with(widgets["details_frame"], api, None)

        mock_render_details.reset_mock()
        mock_get_details.side_effect = RuntimeError("Worker error")
        q_err = queue.Queue()
        worker_err = threading.Thread(target=window.discover_details_worker, args=(api, q_err), daemon=True)
        worker_err.start()
        worker_err.join(timeout=2)

        window.poll_discover_details(q_err, 1, 1, api, state, widgets)
        self.assertEqual(state["selected_api"], api)
        self.assertEqual(widgets["status_label"].text_color, window.COLOR_WARNING)
        self.assertIn("Failed to load specification details", widgets["status_label"].text)
        mock_render_details.assert_called_once_with(widgets["details_frame"], api, None)

    @patch("ui.window.render_discover_details")
    def test_stale_specification_result_is_ignored(self, mock_render_details):
        api_a = {"name": "API A", "provider": "a.example"}
        api_b = {"name": "API B", "provider": "b.example"}
        details_a = {"name": "API A", "endpoints": [{"method": "GET", "path": "/a", "summary": "A"}]}
        details_b = {"name": "API B", "endpoints": [{"method": "GET", "path": "/b", "summary": "B"}]}

        state = _make_discover_state(session_id=1, details_req_id=2)
        widgets = _make_discover_widgets()

        q_a = queue.Queue()
        q_b = queue.Queue()
        q_b.put({"ok": True, "details": details_b, "error": ""})
        q_a.put({"ok": True, "details": details_a, "error": ""})

        # Latest request (req_id=2 for API B) arrives first.
        window.poll_discover_details(q_b, 2, 1, api_b, state, widgets)
        self.assertEqual(state["selected_api"]["name"], "API B")

        # Older request (req_id=1 for API A) finishes later and must be ignored.
        window.poll_discover_details(q_a, 1, 1, api_a, state, widgets)
        self.assertEqual(state["selected_api"]["name"], "API B")
        mock_render_details.assert_called_once_with(widgets["details_frame"], api_b, details_b)
        self.assertEqual(widgets["details_frame"].after_calls, [])

    @patch("ui.window.render_discover_details")
    @patch("ui.window.render_discover_list")
    def test_results_not_applied_after_leaving_discover_screen(
        self, mock_render_list, mock_render_details
    ):
        state = _make_discover_state(session_id=1, directory_req_id=1, details_req_id=1)
        widgets = _make_discover_widgets(exists=True)

        # Simulate navigation away from Discover (session bumped & active_section changed).
        state["active_section"] = "home"
        state["discover_session_id"] = 2

        q_dir = queue.Queue()
        q_dir.put({"ok": True, "apis": [{"name": "Weather", "provider": "w.example"}], "error": ""})
        window.poll_discover_directory(q_dir, 1, 1, state, widgets)

        q_det = queue.Queue()
        q_det.put({"ok": True, "details": {"name": "Weather", "endpoints": []}, "error": ""})
        window.poll_discover_details(q_det, 1, 1, {"name": "Weather"}, state, widgets)

        self.assertEqual(state["directory"], [])
        self.assertIsNone(state["selected_api"])
        mock_render_list.assert_not_called()
        mock_render_details.assert_not_called()
        self.assertEqual(widgets["list_frame"].after_calls, [])
        self.assertEqual(widgets["details_frame"].after_calls, [])

        # Also verify destroyed widgets block empty-queue polling rescheduling.
        destroyed_state = _make_discover_state(session_id=5, directory_req_id=1, details_req_id=1)
        destroyed_widgets = _make_discover_widgets(exists=False)
        window.poll_discover_directory(queue.Queue(), 1, 5, destroyed_state, destroyed_widgets)
        window.poll_discover_details(queue.Queue(), 1, 5, {"name": "X"}, destroyed_state, destroyed_widgets)
        self.assertEqual(destroyed_widgets["list_frame"].after_calls, [])
        self.assertEqual(destroyed_widgets["details_frame"].after_calls, [])

    @patch("ui.window.get_api_details")
    @patch("ui.window.get_api_directory")
    def test_workers_perform_no_tkinter_operations(self, mock_get_dir, mock_get_details):
        mock_get_dir.return_value = [{"name": "API", "provider": "example.com"}]
        mock_get_details.return_value = {"name": "API", "endpoints": []}

        q_dir = queue.Queue()
        q_det = queue.Queue()

        with patch.object(window, "ctk", MagicMock()) as mock_ctk:
            t_dir = threading.Thread(target=window.discover_directory_worker, args=(q_dir,), daemon=True)
            t_det = threading.Thread(
                target=window.discover_details_worker,
                args=({"name": "API"}, q_det),
                daemon=True,
            )
            t_dir.start()
            t_det.start()
            t_dir.join(timeout=2)
            t_det.join(timeout=2)

            self.assertEqual(mock_ctk.mock_calls, [])
            self.assertTrue(q_dir.get_nowait()["ok"])
            self.assertTrue(q_det.get_nowait()["ok"])


if __name__ == "__main__":
    unittest.main()
