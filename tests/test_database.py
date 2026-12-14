import os
import unittest
from unittest.mock import MagicMock, patch

import pymysql

from functions import database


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


class TestDatabaseConnection(unittest.TestCase):
    @patch("functions.database.pymysql.connect")
    @patch("functions.database.load_dotenv")
    def test_connect_database_success(self, mock_load_dotenv, mock_connect):
        fake_conn = MagicMock()
        mock_connect.return_value = fake_conn

        env = {
            "DB_HOST": "localhost",
            "DB_PORT": "3307",
            "DB_USER": "tester",
            "DB_PASSWORD": "secret",
            "DB_NAME": "lookupapi_test",
        }
        with patch.dict(os.environ, env, clear=False):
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
            connect_timeout=10,
        )

    @patch("functions.database.pymysql.connect")
    @patch("functions.database.load_dotenv")
    def test_connect_database_failure_returns_none(self, _mock_load_dotenv, mock_connect):
        mock_connect.side_effect = pymysql.OperationalError(2003, "Can't connect to MySQL server")

        with patch.dict(os.environ, {"DB_PORT": "3306"}, clear=False):
            self.assertIsNone(database.connect_database())

        mock_connect.side_effect = None
        with patch.dict(os.environ, {"DB_PORT": "not-an-int"}, clear=False):
            self.assertIsNone(database.connect_database())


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
    def test_remove_api_closes_cursor_and_respects_connection_open_flag(self, mock_connect_db):
        mock_conn, mock_cursor = self._make_mock_connection(is_open=True)
        mock_cursor.rowcount = 1
        mock_connect_db.return_value = mock_conn

        self.assertTrue(database.remove_API(42))
        mock_conn.commit.assert_called_once()
        mock_cursor.close.assert_called_once()
        mock_conn.close.assert_called_once()

        closed_conn, closed_cursor = self._make_mock_connection(is_open=False)
        closed_cursor.execute.side_effect = pymysql.Error("Connection dropped")
        mock_connect_db.return_value = closed_conn

        self.assertFalse(database.remove_API(42))
        closed_conn.rollback.assert_not_called()
        closed_cursor.close.assert_called_once()
        closed_conn.close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
