import os
import unittest
from unittest.mock import MagicMock, patch

import pymysql

from functions import database
from ui import menu, window


def _sample_api_payload():
    return {
        "name": " Open-Meteo ",
        "category": "Weather",
        "description": "Free weather forecast API",
        "endpoint_url": "https://api.open-meteo.com/v1/forecast",
        "documentation_url": "https://open-meteo.com/en/docs",
        "http_method": "get",
        "requires_auth": False,
    }


def _valid_db_env(**overrides):
    env = {
        "DB_HOST": "localhost",
        "DB_PORT": "3307",
        "DB_USER": "tester",
        "DB_PASSWORD": "secret",
        "DB_NAME": "lookupapi_test",
    }
    env.update(overrides)
    return env


class _FakeLabelWidget:
    def __init__(self):
        self.text = ""
        self.text_color = None

    def configure(self, **kwargs):
        if "text" in kwargs:
            self.text = kwargs["text"]
        if "text_color" in kwargs:
            self.text_color = kwargs["text_color"]

    def winfo_children(self):
        return []


class TestDatabaseConnection(unittest.TestCase):
    def setUp(self):
        database._dotenv_loaded = False

    def tearDown(self):
        database._dotenv_loaded = False

    @patch("functions.database.load_dotenv")
    def test_load_database_config_missing_and_empty_required_vars(self, _mock_load_dotenv):
        for missing_var in ("DB_HOST", "DB_USER", "DB_NAME"):
            with self.subTest(missing_var=missing_var):
                env = _valid_db_env()
                env.pop(missing_var)
                with patch.dict(os.environ, env, clear=True):
                    config, error = database.load_database_config()
                self.assertIsNone(config)
                self.assertIn(missing_var, error)

                empty_env = _valid_db_env(**{missing_var: "   "})
                with patch.dict(os.environ, empty_env, clear=True):
                    config, error = database.load_database_config()
                self.assertIsNone(config)
                self.assertIn(missing_var, error)

    @patch("functions.database.load_dotenv")
    def test_load_database_config_invalid_ports(self, _mock_load_dotenv):
        for bad_port in ("0", "-1", "70000", "not-an-int"):
            with self.subTest(port=bad_port):
                env = _valid_db_env(DB_PORT=bad_port)
                with patch.dict(os.environ, env, clear=True):
                    config, error = database.load_database_config()
                self.assertIsNone(config)
                self.assertIn("DB_PORT", error)

    @patch("functions.database.load_dotenv")
    def test_load_database_config_defaults_port_strips_and_allows_empty_password(
        self, mock_load_dotenv
    ):
        env = {
            "DB_HOST": "  127.0.0.1  ",
            "DB_USER": "  local_user ",
            "DB_NAME": "  lookupapis ",
            "DB_PASSWORD": "",
        }
        with patch.dict(os.environ, env, clear=True):
            config, error = database.load_database_config()
            config_again, error_again = database.load_database_config()

        self.assertEqual(error, "")
        self.assertEqual(error_again, "")
        self.assertEqual(
            config,
            {
                "host": "127.0.0.1",
                "port": 3306,
                "user": "local_user",
                "password": "",
                "database": "lookupapis",
            },
        )
        self.assertEqual(config_again, config)
        mock_load_dotenv.assert_called_once()

    @patch("functions.database.pymysql.connect")
    @patch("functions.database.load_dotenv")
    def test_connect_database_success(self, mock_load_dotenv, mock_connect):
        fake_conn = MagicMock()
        mock_connect.return_value = fake_conn

        with patch.dict(os.environ, _valid_db_env(), clear=True):
            conn = database.connect_database()

        self.assertIs(conn, fake_conn)
        mock_load_dotenv.assert_called_once()
        mock_connect.assert_called_once_with(
            host="localhost",
            port=3307,
            user="tester",
            password="secret",
            database="lookupapi_test",
            cursorclass=pymysql.cursors.DictCursor,
            charset="utf8mb4",
            connect_timeout=10,
            read_timeout=10,
            write_timeout=10,
        )

    @patch("functions.database.pymysql.connect")
    @patch("functions.database.load_dotenv")
    def test_connect_database_failure_returns_none(self, _mock_load_dotenv, mock_connect):
        mock_connect.side_effect = pymysql.OperationalError(2003, "Can't connect to MySQL server")

        with patch.dict(os.environ, _valid_db_env(DB_PORT="3306"), clear=True):
            self.assertIsNone(database.connect_database())
            status, _err = database._get_last_connection_error()
            self.assertEqual(status, "db_error")

        mock_connect.reset_mock()
        mock_connect.side_effect = None
        with patch.dict(os.environ, _valid_db_env(DB_PORT="not-an-int"), clear=True):
            self.assertIsNone(database.connect_database())
            status, err = database._get_last_connection_error()
            self.assertEqual(status, "config_error")
            self.assertIn("DB_PORT", err)
        mock_connect.assert_not_called()


class TestDatabaseOperations(unittest.TestCase):
    def _make_mock_connection(self, is_open=True):
        mock_cursor = MagicMock()
        mock_conn = MagicMock()
        mock_conn.open = is_open
        mock_conn.cursor.return_value = mock_cursor
        return mock_conn, mock_cursor

    @patch("functions.database.connect_database")
    def test_add_api_success_commits_and_closes_resources(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_connect_db.return_value = mock_conn

        result = database.add_API(_sample_api_payload())

        self.assertTrue(result)
        mock_cursor.execute.assert_called_once()
        _query, params = mock_cursor.execute.call_args[0]
        self.assertEqual(
            params,
            (
                "Open-Meteo",
                "Weather",
                "Free weather forecast API",
                "https://api.open-meteo.com/v1/forecast",
                "https://open-meteo.com/en/docs",
                "GET",
                False,
            ),
        )
        mock_conn.commit.assert_called_once()
        mock_conn.rollback.assert_not_called()
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_add_api_duplicate_rolls_back_and_closes_resources(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_cursor.execute.side_effect = pymysql.IntegrityError(1062, "Duplicate entry")
        mock_connect_db.return_value = mock_conn

        result = database.add_API(_sample_api_payload())

        self.assertFalse(result)
        mock_conn.commit.assert_not_called()
        mock_conn.rollback.assert_called_once()
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_add_api_generic_db_error_closes_resources(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_cursor.execute.side_effect = pymysql.OperationalError(2013, "Lost connection")
        mock_connect_db.return_value = mock_conn

        result = database.add_API(_sample_api_payload())

        self.assertFalse(result)
        mock_conn.rollback.assert_called_once()
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_add_api_rejects_invalid_payload_without_connecting(self, mock_connect_db):
        self.assertFalse(database.add_API({"name": "Incomplete"}))
        self.assertFalse(database.add_API("not-a-dict"))
        mock_connect_db.assert_not_called()

    @patch("functions.database.connect_database", return_value=None)
    def test_operations_handle_failed_connection(self, mock_connect_db):
        self.assertFalse(database.add_API(_sample_api_payload()))
        self.assertEqual(database.collect_all_APIs(), [])
        self.assertFalse(database.remove_API(1))
        self.assertEqual(mock_connect_db.call_count, 3)

    @patch("functions.database.connect_database")
    def test_collect_all_apis_closes_cursor_and_connection_on_success_and_error(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_cursor.fetchall.return_value = [{"api_id": 1, "name": "Open-Meteo"}]
        mock_connect_db.return_value = mock_conn

        rows = database.collect_all_APIs()
        self.assertEqual(rows, [{"api_id": 1, "name": "Open-Meteo"}])
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

        err_conn, err_cursor = self._make_mock_connection()
        err_cursor.execute.side_effect = pymysql.Error("Query failed")
        mock_connect_db.return_value = err_conn

        self.assertEqual(database.collect_all_APIs(), [])
        err_cursor.close.assert_called_once()
        err_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_remove_api_attempts_cleanup_even_when_connection_already_closed(
        self, mock_connect_db
    ):
        mock_conn, mock_cursor = self._make_mock_connection(is_open=True)
        mock_cursor.rowcount = 1
        mock_connect_db.return_value = mock_conn

        self.assertTrue(database.remove_API(42))
        mock_conn.commit.assert_called_once()
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

        closed_conn, closed_cursor = self._make_mock_connection(is_open=False)
        closed_cursor.execute.side_effect = pymysql.Error("Connection dropped")
        closed_conn.close.side_effect = pymysql.Error("Already closed")
        mock_connect_db.return_value = closed_conn

        self.assertFalse(database.remove_API(42))
        closed_conn.rollback.assert_not_called()
        closed_cursor.close.assert_called_once()
        closed_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_remove_api_rejects_invalid_ids_without_connecting(self, mock_connect_db):
        invalid_ids = (
            12.8,
            1.5,
            1.0,
            "12.8",
            "abc",
            "",
            "   ",
            "0",
            "-5",
            True,
            False,
            0,
            -1,
            -5,
            None,
        )
        for bad_id in invalid_ids:
            with self.subTest(api_id=bad_id):
                self.assertFalse(database.remove_API(bad_id))
                result = database.remove_saved_API_result(bad_id)
                self.assertFalse(result["ok"])
                self.assertEqual(result["status"], "invalid")
        mock_connect_db.assert_not_called()

    @patch("functions.database.connect_database")
    def test_remove_api_accepts_positive_numeric_strings(self, mock_connect_db):
        for raw_id, expected in (("42", 42), (" 7 ", 7)):
            with self.subTest(raw_id=raw_id):
                mock_conn, mock_cursor = self._make_mock_connection(is_open=True)
                mock_cursor.rowcount = 1
                mock_connect_db.return_value = mock_conn

                result = database._remove_api_result(raw_id)
                self.assertTrue(result["ok"])
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["data"], expected)
                mock_cursor.execute.assert_called_once_with(
                    "DELETE FROM apis WHERE api_id = %s", (expected,)
                )

    @patch("functions.database.connect_database")
    def test_cleanup_and_rollback_failures_preserve_structured_results(self, mock_connect_db):
        add_conn, add_cursor = self._make_mock_connection(is_open=True)
        add_cursor.execute.side_effect = pymysql.IntegrityError(1062, "Duplicate entry")
        add_conn.rollback.side_effect = pymysql.Error("Rollback failed")
        add_cursor.close.side_effect = pymysql.Error("Cursor close failed")
        add_conn.close.side_effect = pymysql.Error("Connection close failed")
        mock_connect_db.return_value = add_conn

        dup_result = database._add_api_result(_sample_api_payload())
        self.assertFalse(dup_result["ok"])
        self.assertEqual(dup_result["status"], "duplicate")
        add_conn.rollback.assert_called_once()
        add_cursor.close.assert_called_once()
        add_conn.close.assert_called_once()

        rm_conn, rm_cursor = self._make_mock_connection(is_open=True)
        rm_cursor.execute.side_effect = pymysql.OperationalError(2013, "Lost connection")
        rm_conn.rollback.side_effect = pymysql.Error("Rollback failed")
        rm_cursor.close.side_effect = pymysql.Error("Cursor close failed")
        rm_conn.close.side_effect = pymysql.Error("Connection close failed")
        mock_connect_db.return_value = rm_conn

        rm_result = database._remove_api_result(5)
        self.assertFalse(rm_result["ok"])
        self.assertEqual(rm_result["status"], "db_error")
        rm_conn.rollback.assert_called_once()
        rm_cursor.close.assert_called_once()
        rm_conn.close.assert_called_once()

    @patch("functions.database.save_activity")
    @patch("functions.database.connect_database")
    def test_activity_logging_failure_does_not_fail_committed_db_operations(
        self, mock_connect_db, mock_save_activity
    ):
        mock_save_activity.side_effect = RuntimeError("Disk full")

        add_conn, _add_cursor = self._make_mock_connection(is_open=True)
        mock_connect_db.return_value = add_conn
        save_res = database.save_API_result(_sample_api_payload())
        self.assertTrue(save_res["ok"])
        self.assertEqual(save_res["status"], "success")
        add_conn.commit.assert_called_once()

        mock_save_activity.side_effect = None
        mock_save_activity.return_value = False
        rm_conn, rm_cursor = self._make_mock_connection(is_open=True)
        rm_cursor.rowcount = 1
        mock_connect_db.return_value = rm_conn
        rm_res = database.remove_saved_API_result(7, api_name="Open-Meteo")
        self.assertTrue(rm_res["ok"])
        self.assertEqual(rm_res["status"], "success")
        rm_conn.commit.assert_called_once()

    @patch("functions.database.connect_database")
    def test_connection_still_closes_when_cursor_close_fails(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection(is_open=True)
        mock_cursor.execute.side_effect = pymysql.OperationalError(2013, "Lost connection")
        mock_cursor.close.side_effect = pymysql.Error("Cursor close failed")
        mock_connect_db.return_value = mock_conn

        result = database._add_api_result(_sample_api_payload())
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "db_error")
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("functions.database.connect_database")
    def test_fetch_saved_apis_result_distinguishes_success_empty_and_errors(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_cursor.fetchall.return_value = [
            {"api_id": 1, "name": "Open-Meteo", "category": "Weather"}
        ]
        mock_connect_db.return_value = mock_conn

        ok_res = database.fetch_saved_APIs_result()
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["status"], "success")
        self.assertEqual(len(ok_res["data"]), 1)
        self.assertEqual(ok_res["data"][0]["name"], "Open-Meteo")

        empty_conn, empty_cursor = self._make_mock_connection()
        empty_cursor.fetchall.return_value = []
        mock_connect_db.return_value = empty_conn

        empty_res = database.fetch_saved_APIs_result()
        self.assertTrue(empty_res["ok"])
        self.assertEqual(empty_res["status"], "empty")
        self.assertEqual(empty_res["data"], [])

        err_conn, err_cursor = self._make_mock_connection()
        err_cursor.execute.side_effect = pymysql.Error("Query failed")
        mock_connect_db.return_value = err_conn

        err_res = database.fetch_saved_APIs_result()
        self.assertFalse(err_res["ok"])
        self.assertEqual(err_res["status"], "db_error")
        self.assertEqual(err_res["data"], [])

        database._set_last_connection_error("config_error", "Missing DB_HOST")
        with patch("functions.database.connect_database") as mock_cfg_fail:
            def _fail_cfg():
                database._set_last_connection_error("config_error", "Missing DB_HOST")
                return None

            mock_cfg_fail.side_effect = _fail_cfg
            cfg_res = database.fetch_saved_APIs_result()
        self.assertFalse(cfg_res["ok"])
        self.assertEqual(cfg_res["status"], "config_error")
        self.assertIn("DB_HOST", cfg_res["error"])

    @patch("functions.database.save_activity")
    @patch("functions.database.connect_database")
    def test_save_api_result_statuses_and_activity_log(self, mock_connect_db, mock_save_activity):
        bad_res = database.save_API_result("not-a-dict")
        self.assertEqual(bad_res["status"], "invalid")
        mock_save_activity.assert_not_called()

        mock_conn, mock_cursor = self._make_mock_connection()
        mock_connect_db.return_value = mock_conn
        ok_res = database.save_API_result(_sample_api_payload())
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["status"], "success")
        mock_save_activity.assert_called_once_with("Open-Meteo", "Saved", "N/A")

        mock_save_activity.reset_mock()
        dup_conn, dup_cursor = self._make_mock_connection()
        dup_cursor.execute.side_effect = pymysql.IntegrityError(1062, "Duplicate entry")
        mock_connect_db.return_value = dup_conn
        dup_res = database.save_API_result(_sample_api_payload())
        self.assertFalse(dup_res["ok"])
        self.assertEqual(dup_res["status"], "duplicate")
        mock_save_activity.assert_not_called()

    @patch("functions.database.save_activity")
    @patch("functions.database.connect_database")
    def test_remove_saved_api_result_statuses_and_activity_log(
        self, mock_connect_db, mock_save_activity
    ):
        mock_conn, mock_cursor = self._make_mock_connection()
        mock_cursor.rowcount = 1
        mock_connect_db.return_value = mock_conn

        ok_res = database.remove_saved_API_result(7, api_name="Open-Meteo")
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["status"], "success")
        mock_save_activity.assert_called_once_with("Open-Meteo", "Removed", "N/A")

        mock_save_activity.reset_mock()
        miss_conn, miss_cursor = self._make_mock_connection()
        miss_cursor.rowcount = 0
        mock_connect_db.return_value = miss_conn

        miss_res = database.remove_saved_API_result(99, api_name="Missing")
        self.assertFalse(miss_res["ok"])
        self.assertEqual(miss_res["status"], "not_found")
        mock_save_activity.assert_not_called()

        err_conn, err_cursor = self._make_mock_connection()
        err_cursor.execute.side_effect = pymysql.Error("Delete failed")
        mock_connect_db.return_value = err_conn

        err_res = database.remove_saved_API_result(7, api_name="Open-Meteo")
        self.assertFalse(err_res["ok"])
        self.assertEqual(err_res["status"], "db_error")
        mock_save_activity.assert_not_called()


class TestDatabaseUIFeedback(unittest.TestCase):
    @patch("ui.window.save_API_result")
    def test_handle_save_api_feedback_for_all_statuses(self, mock_save_result):
        cases = [
            ({"ok": True, "status": "success", "error": ""}, "saved successfully", window.COLOR_SUCCESS),
            ({"ok": False, "status": "duplicate", "error": "dup"}, "already saved", window.COLOR_WARNING),
            ({"ok": False, "status": "invalid", "error": "Missing name"}, "Missing name", window.COLOR_WARNING),
            ({"ok": False, "status": "config_error", "error": "Missing DB_HOST"}, "DB_HOST", window.COLOR_ERROR),
            ({"ok": False, "status": "db_error", "error": "DB offline"}, "DB offline", window.COLOR_ERROR),
        ]
        for db_result, expected_text, expected_color in cases:
            with self.subTest(status=db_result["status"]):
                mock_save_result.return_value = db_result
                status_label = _FakeLabelWidget()
                state = {"selected_api": _sample_api_payload()}
                window.handle_save_api(state, {"status_label": status_label})
                self.assertIn(expected_text, status_label.text)
                self.assertEqual(status_label.text_color, expected_color)

    @patch("ui.menu.font_ui", return_value=None)
    @patch("ui.menu.ctk")
    @patch("ui.menu.fetch_saved_APIs_result")
    def test_populate_saved_apis_list_distinguishes_empty_and_errors(
        self, mock_fetch, mock_ctk, _mock_font_ui
    ):
        list_frame = _FakeLabelWidget()
        details_frame = _FakeLabelWidget()
        status_label = _FakeLabelWidget()

        mock_fetch.return_value = {"ok": True, "status": "empty", "data": [], "error": ""}
        menu.populate_saved_apis_list(list_frame, details_frame, {}, status_label)
        empty_texts = [call.kwargs.get("text", "") for call in mock_ctk.CTkLabel.call_args_list]
        self.assertTrue(any("No saved APIs found." in txt for txt in empty_texts))

        mock_ctk.reset_mock()
        mock_fetch.return_value = {
            "ok": False,
            "status": "db_error",
            "data": [],
            "error": "Could not connect to the MySQL database.",
        }
        menu.populate_saved_apis_list(list_frame, details_frame, {}, status_label)
        err_texts = [call.kwargs.get("text", "") for call in mock_ctk.CTkLabel.call_args_list]
        self.assertTrue(any("Could not connect" in txt for txt in err_texts))
        self.assertEqual(status_label.text_color, menu.COLOR_ERROR)

    @patch("ui.menu.messagebox.askyesno", return_value=True)
    @patch("ui.menu.remove_saved_API_result")
    def test_delete_selected_saved_api_distinguishes_not_found_and_db_errors(
        self, mock_remove, _mock_confirm
    ):
        list_frame = _FakeLabelWidget()
        details_frame = _FakeLabelWidget()
        status_label = _FakeLabelWidget()
        state = {"selected_api": {"api_id": 10, "name": "Test API"}}

        mock_remove.return_value = {"ok": False, "status": "not_found", "error": "Not found"}
        menu.delete_selected_saved_api(list_frame, details_frame, state, status_label)
        self.assertIn("not found", status_label.text.lower())
        self.assertEqual(status_label.text_color, menu.COLOR_WARNING)

        mock_remove.return_value = {
            "ok": False,
            "status": "config_error",
            "error": "Missing DB_NAME",
        }
        menu.delete_selected_saved_api(list_frame, details_frame, state, status_label)
        self.assertIn("DB_NAME", status_label.text)
        self.assertEqual(status_label.text_color, menu.COLOR_ERROR)

        mock_remove.return_value = {
            "ok": False,
            "status": "db_error",
            "error": "Database offline",
        }
        menu.delete_selected_saved_api(list_frame, details_frame, state, status_label)
        self.assertIn("Database offline", status_label.text)
        self.assertEqual(status_label.text_color, menu.COLOR_ERROR)


if __name__ == "__main__":
    unittest.main()
