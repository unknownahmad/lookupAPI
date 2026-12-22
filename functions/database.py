import os
import threading

from dotenv import load_dotenv
import pymysql

from functions.decorators import log_execution
from functions.logger import get_logger
from functions.models import SavedAPI
from functions.utils import save_activity

REQUIRED_API_FIELDS = (
    "name",
    "category",
    "description",
    "endpoint_url",
    "documentation_url",
    "http_method",
    "requires_auth",
)
REQUIRED_DB_ENV_VARS = ("DB_HOST", "DB_USER", "DB_NAME")
DEFAULT_DB_PORT = 3306
DEFAULT_DB_TIMEOUT = 10
DEFAULT_DB_CHARSET = "utf8mb4"

_dotenv_loaded = False
_connection_state = threading.local()


def _ensure_dotenv_loaded():
    """Load .env settings once per process instead of repeating disk reads on every call."""
    global _dotenv_loaded
    if not _dotenv_loaded:
        load_dotenv()
        _dotenv_loaded = True


def _set_last_connection_error(status, error):
    """Record the last connect_database() error status on the current thread."""
    _connection_state.status = status
    _connection_state.error = error


def _get_last_connection_error():
    """Return the last connect_database() error tuple (status, message) on this thread."""
    status = getattr(_connection_state, "status", "db_error")
    error = getattr(_connection_state, "error", "Could not connect to the MySQL database.")
    return status, error


def _build_db_result(ok, status, data=None, error=""):
    """Build a consistent structured database result dictionary."""
    return {
        "ok": ok,
        "status": status,
        "data": data,
        "error": error,
    }


def load_database_config():
    """Load and validate MySQL configuration from environment variables."""
    _ensure_dotenv_loaded()

    missing = []
    values = {}
    for var_name in REQUIRED_DB_ENV_VARS:
        cleaned = str(os.getenv(var_name) or "").strip()
        if not cleaned:
            missing.append(var_name)
        else:
            values[var_name] = cleaned

    if missing:
        return None, f"Missing required database configuration: {', '.join(missing)}."

    raw_port = os.getenv("DB_PORT")
    port_text = "" if raw_port is None else str(raw_port).strip()
    if not port_text:
        db_port = DEFAULT_DB_PORT
    else:
        try:
            db_port = int(port_text)
        except ValueError:
            return None, f"Invalid DB_PORT '{port_text}': must be an integer between 1 and 65535."
        if not (1 <= db_port <= 65535):
            return None, f"Invalid DB_PORT '{db_port}': must be between 1 and 65535."

    raw_password = os.getenv("DB_PASSWORD")
    db_password = "" if raw_password is None else raw_password

    return (
        {
            "host": values["DB_HOST"],
            "port": db_port,
            "user": values["DB_USER"],
            "password": db_password,
            "database": values["DB_NAME"],
        },
        "",
    )


def _close_db_resources(cursor, connection):
    """Safely close cursor and connection without masking the original database error."""
    logger = get_logger("lookupapi.database")
    if cursor is not None:
        try:
            cursor.close()
        except Exception as error:
            logger.warning("Error closing database cursor (%s).", type(error).__name__)

    if connection is not None:
        try:
            connection.close()
        except Exception as error:
            logger.warning("Error closing database connection (%s).", type(error).__name__)


def _safe_rollback(connection):
    """Roll back an open connection without letting rollback errors mask the original failure."""
    if connection is not None and getattr(connection, "open", False):
        try:
            connection.rollback()
        except Exception as error:
            get_logger("lookupapi.database").warning(
                "Error rolling back database transaction (%s).", type(error).__name__
            )


def _record_activity_safely(api_name, action):
    """Record an activity entry without letting logging failures break a committed DB action."""
    logger = get_logger("lookupapi.database")
    try:
        recorded = save_activity(api_name, action, "N/A")
        if not recorded:
            logger.warning("Activity log entry was not recorded for action '%s'.", action)
    except Exception as error:
        logger.warning(
            "Failed to record activity log entry for action '%s' (%s).",
            action,
            type(error).__name__,
        )


def connect_database():
    """Create and return a MySQL database connection using validated .env settings."""
    logger = get_logger("lookupapi.database")
    _set_last_connection_error("db_error", "Could not connect to the MySQL database.")

    config, config_error = load_database_config()
    if config is None:
        logger.error("Database configuration invalid: %s", config_error)
        _set_last_connection_error("config_error", config_error)
        return None

    try:
        connection = pymysql.connect(
            host=config["host"],
            port=config["port"],
            user=config["user"],
            password=config["password"],
            database=config["database"],
            cursorclass=pymysql.cursors.DictCursor,
            charset=DEFAULT_DB_CHARSET,
            connect_timeout=DEFAULT_DB_TIMEOUT,
            read_timeout=DEFAULT_DB_TIMEOUT,
            write_timeout=DEFAULT_DB_TIMEOUT,
        )
        _set_last_connection_error("", "")
        logger.info("Database connected successfully.")
        return connection
    except (pymysql.Error, ValueError, TypeError) as error:
        logger.error("Database connection failed (%s).", type(error).__name__)
        _set_last_connection_error("db_error", "Could not connect to the MySQL database.")
        return None


def _open_connection_or_error(default_data=None):
    """Open a database connection or return a structured config_error/db_error result."""
    _set_last_connection_error("db_error", "Could not connect to the MySQL database.")
    connection = connect_database()
    if connection is None:
        status, error = _get_last_connection_error()
        return None, _build_db_result(False, status, data=default_data, error=error)
    return connection, None


def _prepare_api_insert_values(api):
    """Validate and normalize a saved API dictionary into a MySQL insert tuple."""
    logger = get_logger("lookupapi.database")
    if not isinstance(api, dict):
        logger.warning("Invalid API data passed to add_API.")
        return None

    for field in REQUIRED_API_FIELDS:
        if field not in api:
            logger.warning("Missing required API field: %s", field)
            return None

    name = str(api["name"] or "").strip()[:100]
    if not name:
        logger.warning("Missing required API field: name")
        return None

    return (
        name,
        str(api["category"] or "General").strip()[:50],
        str(api["description"] or "No description available"),
        str(api["endpoint_url"] or "").strip()[:500],
        str(api["documentation_url"] or "").strip()[:500],
        str(api["http_method"] or "GET").strip().upper()[:10],
        bool(api["requires_auth"]),
    )


def _validate_api_id(api_id):
    """Validate that api_id is a positive integer or ASCII digit string.

    Numeric strings such as "42" are intentionally accepted for backwards compatibility
    with existing callers that pass string IDs from UI/model inputs. Floats (e.g. 12.8),
    booleans, zero, negative values, and non-digit strings are rejected.
    """
    logger = get_logger("lookupapi.database")
    if isinstance(api_id, bool):
        logger.warning("Invalid API ID type passed to remove_API.")
        return None, "Invalid API ID."

    if isinstance(api_id, int):
        parsed_id = api_id
    elif isinstance(api_id, str):
        cleaned = api_id.strip()
        if not cleaned or not cleaned.isascii() or not cleaned.isdigit():
            logger.warning("Invalid API ID value passed to remove_API.")
            return None, "Invalid API ID."
        parsed_id = int(cleaned)
    else:
        logger.warning("Invalid API ID type passed to remove_API.")
        return None, "Invalid API ID."

    if parsed_id <= 0:
        logger.warning("Non-positive API ID passed to remove_API.")
        return None, "Invalid API ID: must be a positive integer."

    return parsed_id, ""


def _collect_all_apis_result():
    """Retrieve all saved API rows with structured success, empty, or error status."""
    logger = get_logger("lookupapi.database")
    connection, conn_error = _open_connection_or_error(default_data=[])
    if conn_error is not None:
        return conn_error

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT * FROM apis ORDER BY api_id")
        rows = list(cursor.fetchall())
        status = "success" if rows else "empty"
        return _build_db_result(True, status, data=rows)
    except pymysql.Error as error:
        logger.error("Error retrieving saved APIs (%s).", type(error).__name__)
        return _build_db_result(
            False, "db_error", data=[], error="Could not retrieve saved APIs from the database."
        )
    finally:
        _close_db_resources(cursor, connection)


def _add_api_result(api):
    """Insert a new API record with structured success, duplicate, invalid, or error status."""
    logger = get_logger("lookupapi.database")
    values = _prepare_api_insert_values(api)
    if values is None:
        return _build_db_result(False, "invalid", error="Invalid or incomplete API data.")

    connection, conn_error = _open_connection_or_error()
    if conn_error is not None:
        return conn_error

    cursor = None
    try:
        cursor = connection.cursor()
        query = """
        INSERT INTO apis
        (name, category, description, endpoint_url,
         documentation_url, http_method, requires_auth)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(query, values)
        connection.commit()
        return _build_db_result(True, "success", data=api)
    except pymysql.IntegrityError as error:
        _safe_rollback(connection)
        if error.args and error.args[0] == 1062:
            logger.warning("API record already exists in database.")
            return _build_db_result(
                False, "duplicate", error="This API is already saved."
            )
        logger.error("Database integrity error adding API (%s).", type(error).__name__)
        return _build_db_result(
            False, "db_error", error="Database error while saving the API."
        )
    except pymysql.Error as error:
        _safe_rollback(connection)
        logger.error("Database error adding API (%s).", type(error).__name__)
        return _build_db_result(
            False, "db_error", error="Database error while saving the API."
        )
    finally:
        _close_db_resources(cursor, connection)


def _remove_api_result(api_id):
    """Delete an API record by api_id with structured success, not_found, invalid, or error status."""
    logger = get_logger("lookupapi.database")
    parsed_id, id_error = _validate_api_id(api_id)
    if parsed_id is None:
        return _build_db_result(False, "invalid", error=id_error)

    connection, conn_error = _open_connection_or_error()
    if conn_error is not None:
        return conn_error

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("DELETE FROM apis WHERE api_id = %s", (parsed_id,))
        connection.commit()
        if cursor.rowcount == 0:
            logger.info("No saved API found for deletion.")
            return _build_db_result(
                False, "not_found", error="No saved API found with that ID."
            )
        return _build_db_result(True, "success", data=parsed_id)
    except pymysql.Error as error:
        _safe_rollback(connection)
        logger.error("Database error removing API (%s).", type(error).__name__)
        return _build_db_result(
            False, "db_error", error="Database error while removing the API."
        )
    finally:
        _close_db_resources(cursor, connection)


def collect_all_APIs():
    """Retrieve and return all saved API records from the database."""
    return _collect_all_apis_result()["data"]


def add_API(api):
    """Insert a new API record into the database if it is valid and unique."""
    return _add_api_result(api)["ok"]


def remove_API(api_id):
    """Delete a saved API record from the database using its api_id."""
    return _remove_api_result(api_id)["ok"]


@log_execution
def save_API_result(api):
    """Save an API and return a structured result distinguishing duplicate, invalid, and DB errors."""
    logger = get_logger("lookupapi.database")
    if isinstance(api, SavedAPI):
        saved_model = api
    elif isinstance(api, dict):
        saved_model = SavedAPI.from_dict(api)
    else:
        logger.warning("Rejected invalid API payload type in save_API.")
        return _build_db_result(False, "invalid", error="Invalid API payload.")

    if not saved_model.name:
        logger.warning("Cannot save an API without a name.")
        return _build_db_result(False, "invalid", error="Cannot save an API without a name.")

    payload = saved_model.to_dict()
    result = _add_api_result(payload)
    if result["ok"]:
        _record_activity_safely(saved_model.name, "Saved")
        logger.info("Saved API record successfully.")
        return _build_db_result(True, "success", data=payload)
    return result


@log_execution
def save_API(api):
    """Save an API (dict or SavedAPI) to MySQL and record the action in the activity log."""
    return save_API_result(api)["ok"]


def get_saved_api_models():
    """Return all saved APIs from the database as SavedAPI model objects."""
    rows = collect_all_APIs()
    models = []
    for row in rows:
        if isinstance(row, SavedAPI):
            models.append(row)
        elif isinstance(row, dict):
            models.append(SavedAPI.from_dict(row))
    return models


@log_execution
def fetch_saved_APIs_result():
    """Return all saved APIs as dictionaries inside a structured result."""
    raw_result = _collect_all_apis_result()
    if not raw_result["ok"]:
        return _build_db_result(
            False, raw_result["status"], data=[], error=raw_result["error"]
        )

    items = []
    for row in raw_result["data"]:
        if isinstance(row, SavedAPI):
            items.append(row.to_dict())
        elif isinstance(row, dict):
            items.append(SavedAPI.from_dict(row).to_dict())
    status = "success" if items else "empty"
    return _build_db_result(True, status, data=items)


@log_execution
def get_saved_APIs():
    """Return all saved APIs from the database as UI- and DB-compatible dictionaries."""
    return fetch_saved_APIs_result()["data"]


@log_execution
def remove_saved_API_result(api_id, api_name=None):
    """Remove a saved API by ID and return a structured result."""
    logger = get_logger("lookupapi.database")
    parsed_id, id_error = _validate_api_id(api_id)
    if parsed_id is None:
        return _build_db_result(False, "invalid", error=id_error)

    resolved_name = api_name
    if not resolved_name:
        resolved_name = f"API #{parsed_id}"
        for api in get_saved_api_models():
            if api.api_id is not None and str(api.api_id) == str(parsed_id):
                resolved_name = api.name or resolved_name
                break

    result = _remove_api_result(parsed_id)
    if result["ok"]:
        _record_activity_safely(resolved_name, "Removed")
        logger.info("Removed saved API record successfully.")
    return result


@log_execution
def remove_saved_API(api_id):
    """Remove a saved API by ID and record the action in the activity log."""
    return remove_saved_API_result(api_id)["ok"]
