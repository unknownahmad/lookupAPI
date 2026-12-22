# LOOKUPAPI

LOOKUPAPI is a Python desktop application I built for browsing, discovering, saving, and testing public REST APIs in one place.

When learning how REST APIs work, you often have to look through long documentation pages to find free endpoints without API keys, check OpenAPI files in one tab, track bookmarks somewhere else, and open a separate HTTP tool to send a request. LOOKUPAPI brings those steps together into a simple desktop app aimed at students and beginner Python developers.

## Features

- **Browse a verified API catalogue:** Load 15 public APIs that do not require API keys from `data/verified_free_apis.json`, grouped alphabetically by category (`Education`, `Entertainment`, `Finance`, `Geography`, `Open Data`, `Science`, `Technology`, and `Weather`).
- **Discover live APIs:** Fetch the public [APIs.guru](https://apis.guru/) directory asynchronously over HTTPS and search by API name or provider without freezing the GUI.
- **View API details and endpoints:** Download a discovered API's OpenAPI/Swagger specification in the background to inspect its description, documentation link, base URL, and available endpoints.
- **Test public APIs with `GET`:** Send real HTTP `GET` requests with editable URLs, query parameters, and request headers (only `GET` requests are supported).
- **Inspect responses:** View the HTTP status code (or specific failure reason), response time in milliseconds, pretty-printed JSON or plain-text output (truncated for display if large), and Copy/Clear buttons.
- **Save and manage APIs in MySQL:** Save discovered APIs to a local MySQL database, inspect saved details, and remove entries with confirmation, with distinct feedback for duplicates, missing records, config errors, and database unavailability.
- **Activity history:** Log timestamped save and removal actions to `data/activity_log.txt` and view them in the app.

## Security and Reliability Highlights

- **URL and SSRF validation (`functions/validators.py`):** Accepts only `http://` and `https://` URLs with valid ports (`1–65535`), rejects embedded credentials, blocks `localhost`/local aliases and non-public IPv4/IPv6 literals (including IPv4-mapped IPv6), and checks DNS resolution results via `socket.getaddrinfo()` before sending requests.
- **Header validation (`functions/validators.py`):** Rejects leading, trailing, and embedded CR/LF (`\r`, `\n`) characters in header names and values before trimming horizontal whitespace, and checks header names against an RFC token regex.
- **Redirect safety and cross-origin header allowlist (`functions/http_client.py`):** Sends outbound requests with `allow_redirects=False`, validates every redirect hop (maximum of 5 redirects, loop detection, original query params dropped after the first hop), and keeps only allowlisted safe headers (`Accept`, `Accept-Encoding`, `Accept-Language`, `Cache-Control`, `User-Agent`) when redirecting to a different origin.
- **Bounded streaming downloads (`functions/http_client.py`):** Streams HTTP responses incrementally with `stream=True` and enforces decompressed byte caps (`1 MiB` for API tester responses, `5 MiB` for OpenAPI specs, and `20 MiB` for the APIs.guru directory) rather than trusting `Content-Length` alone. Intermediate and oversized responses are closed cleanly.
- **Responsive background workers (`ui/window.py`, `ui/api_tester_panel.py`, `ui/response_panel.py`):** Runs directory fetches, OpenAPI specification downloads, and API tester requests on daemon threads communicating via `queue.Queue` and Tkinter `after()` polling, with stale-request/navigation guards, worker exception recovery, and specific status badges for redirect and size failures.
- **Database configuration and cleanup (`functions/database.py`):** Validates required `.env` variables (`DB_HOST`, `DB_USER`, `DB_NAME`) and `DB_PORT` (`1–65535`) before connecting, configures `utf8mb4` and 10-second connect/read/write timeouts, uses parameterized SQL queries, isolates rollback and cursor/connection cleanup failures, and distinguishes `success`, `empty`, `duplicate`, `not_found`, `invalid`, `config_error`, and `db_error` statuses.

## Technologies

- **Python 3:** Core programming language for the backend logic and GUI (tested locally on Python 3.14).
- **CustomTkinter (`customtkinter`):** Desktop GUI framework used for all screens and controls.
- **Requests (`requests`):** Sends streamed HTTP `GET` requests to APIs.guru and public APIs through the shared client helper.
- **MySQL + PyMySQL (`PyMySQL`):** Stores and retrieves saved APIs in a local relational database.
- **python-dotenv (`python-dotenv`):** Loads MySQL connection settings from a local `.env` file.
- **Python Standard Library:** `unittest`, `unittest.mock`, and `tempfile` (offline automated tests), `logging` (application logging), `functools` (decorator wrapper), `re`, `urllib.parse`, `ipaddress`, and `socket` (URL, IP, DNS, and header validation), `json`, `math`, `os`, `time`, and `datetime` (parsing, finite timeout checks, file paths, timing, timestamps), plus `threading` and `queue` (background workers for Discover APIs and Test APIs).

## Screenshots and Demo

1. **Home:** Shows summary counts for saved APIs, logged events, and the 15 catalogue APIs, with quick navigation buttons.

<img width="1153" height="714" alt="Screenshot 2026-11-24 at 14 45 41" src="https://github.com/user-attachments/assets/38184f0f-1941-4e39-b53b-0ea58189d321" />

2. **Discover APIs:** Search the APIs.guru directory, open an API to view its OpenAPI specification and endpoints, and click **Save API** to store it in MySQL.

<img width="1153" height="713" alt="Screenshot 2026-11-24 at 14 45 56" src="https://github.com/user-attachments/assets/f054b3e9-572f-429c-94eb-a042ac16ca3b" />

3. **My Saved APIs:** Select a saved API from MySQL to inspect its documentation link, endpoint URL, and description, or remove it.

<img width="1150" height="715" alt="Screenshot 2026-11-24 at 14 46 19" src="https://github.com/user-attachments/assets/fe3d5ed1-4f68-4a39-afbf-84a3b301dbe3" />

4. **Test APIs:** Pick a verified public API by category, edit its URL, parameters, or headers, and click **Send Request** to inspect the live response.

<img width="1148" height="712" alt="Screenshot 2026-11-24 at 14 47 13" src="https://github.com/user-attachments/assets/26389222-0e76-4231-acb3-1c21903ab7a0" />
<img width="1157" height="713" alt="Screenshot 2026-11-24 at 14 48 43" src="https://github.com/user-attachments/assets/81faff09-8586-4443-bff9-7f0a1d418573" />

5. **Activity History:** View timestamped save and remove actions stored in `data/activity_log.txt`.

<img width="1150" height="710" alt="Screenshot 2026-11-24 at 14 46 33" src="https://github.com/user-attachments/assets/d2cde97b-68e6-4972-9a9a-e04149721552" />

### Demo Video

Watch the application walkthrough on GitHub:

https://github.com/user-attachments/assets/3c283c28-6a3c-4f20-99c2-334daa9a5a90

## Project Structure

```text
lookupAPI/
├── main.py                         # Entry point that launches the GUI
├── requirements.txt                # Required third-party Python packages
├── schema.sql                      # MySQL database and apis table creation script
├── .env.example                    # Example MySQL environment variables
├── .gitignore                      # Ignores venv, __pycache__, .env, and runtime logs
├── README.md                       # Project documentation
├── data/
│   ├── verified_free_apis.json     # 15 verified unauthenticated public APIs
│   ├── API_CATALOGUE_REPORT.md     # Verification notes for the 15-API catalogue
│   └── activity_log.txt            # Timestamped save and removal log
├── functions/
│   ├── models.py                   # APIResource, CatalogAPI, and SavedAPI classes
│   ├── catalogue.py                # Catalogue loading, generators, lambda sorting, and notes
│   ├── http_client.py              # Safe streamed GET helper, redirect checks, header allowlist, size caps
│   ├── api_directory.py            # Live APIs.guru fetch, search, and OpenAPI spec parser
│   ├── api_tester.py               # Live HTTP GET tester, bounded reading, and response formatter
│   ├── database.py                 # MySQL config validation, timeouts, structured CRUD results, cleanup
│   ├── validators.py               # URL/IPv4/IPv6/DNS SSRF checks and CR/LF-safe header validation
│   ├── decorators.py               # @log_execution decorator using functools.wraps
│   ├── logger.py                   # Standard Python logging setup (console + data/lookupapi.log)
│   └── utils.py                    # Number parsing helpers and activity log read/write helpers
├── tests/
│   ├── test_core.py                # Smoke tests for core backend helper functions (3 tests)
│   ├── test_validators.py          # URL syntax/ports, SSRF, credentials, and header tests (13 tests)
│   ├── test_api_directory.py       # Directory parsing/caching, OpenAPI endpoints, spec limits (11 tests)
│   ├── test_api_tester.py          # GET execution, redirects, allowlist, bounded streaming (14 tests)
│   ├── test_database.py            # Config validation, timeouts, cleanup, structured results, UI (23 tests)
│   ├── test_discover_async.py      # Async Discover workers, polling, stale/nav guards (7 tests)
│   └── test_integration.py         # Cross-module offline integration & worker recovery tests (6 tests)
└── ui/
    ├── window.py                   # Main window, navigation, and async Discover APIs screen
    ├── menu.py                     # Sidebar, Home, My Saved APIs, and Activity History views
    ├── test_apis_screen.py         # Test APIs catalogue browser and category filter bar
    ├── api_tester_panel.py         # GET request inputs and guarded background request thread
    ├── response_panel.py           # Status/security/timing badges, response box, Copy/Clear buttons
    └── theme.py                    # Shared dark theme colors, spacing, and font helpers
```

The backend is organized into `main.py` plus ten focused modules under `functions/` (11 files total), while `ui/` holds the CustomTkinter interface, `data/` holds the JSON catalogue and logs, and `tests/` holds seven offline unit and integration test modules.

## How to Install and Run

1. **Clone the repository:**

```bash
git clone https://github.com/unknownahmad/lookupAPI.git
cd lookupAPI
```

2. **Create and activate a virtual environment:**

```bash
python3 -m venv venv
source venv/bin/activate
```

3. **Install dependencies:**

```bash
pip install -r requirements.txt
```

4. **Create the MySQL database using `schema.sql`:**

Make sure MySQL Server is running locally, then run:

```bash
mysql -u root -p < schema.sql
```

5. **Configure `.env` using `.env.example`:**

Copy `.env.example` to `.env` and fill in your local MySQL credentials:

```bash
cp .env.example .env
```

The `.env.example` file contains:

```env
# Required MySQL configuration
DB_HOST=127.0.0.1
DB_USER=your_mysql_user
DB_NAME=lookupapis

# Optional MySQL settings (DB_PORT defaults to 3306; DB_PASSWORD may be empty)
DB_PORT=3306
DB_PASSWORD=your_mysql_password
```

`DB_HOST`, `DB_USER`, and `DB_NAME` are required non-empty values. `DB_PORT` defaults to `3306` (validated to be in `1–65535`), and `DB_PASSWORD` may be empty for local passwordless MySQL setups.

6. **Run the application:**

```bash
python main.py
```

*(If `venv` is not activated on macOS/Linux, run `./venv/bin/python main.py` directly.)*

The desktop window stays open until you click **Exit** in the sidebar or close the window. If MySQL is unavailable, `.env` configuration is invalid, or a network request fails, the app catches the error, shows clear feedback, and continues running without crashing.

## How to Use LOOKUPAPI

1. **Browse the catalogue (`Test APIs`):** Open **Test APIs** from the sidebar or Home screen and filter by category (`All`, `Education`, `Entertainment`, `Finance`, `Geography`, `Open Data`, `Science`, `Technology`, `Weather`).
2. **Test an API:** Select any API in **Test APIs** to prefill its `GET` URL, query parameters, and headers. Edit any values if needed, then click **Send Request** to see the status code, response time in ms, and formatted output.
3. **Discover live APIs (`Discover APIs`):** Open **Discover APIs** to load the APIs.guru directory and type in the search bar to filter by API name or provider.
4. **View API details:** Click any search result to download its OpenAPI specification and inspect its description, documentation link, base URL, and endpoints.
5. **Save an API:** While viewing an API in **Discover APIs**, click **Save API** to store it in your MySQL database.
6. **View or remove saved APIs (`My Saved APIs`):** Open **My Saved APIs** to view saved records from MySQL or select one and click **Remove Saved API** (with confirmation) to delete it.
7. **View activity history (`Activity History`):** Open **Activity History** to see timestamped `Saved` and `Removed` entries recorded in `data/activity_log.txt`.

## Scope and Limitations

- The built-in Test APIs catalogue contains 15 entries marked as requiring no authentication. Individual services may still have usage limits, availability issues, or terms that should be checked in their official documentation.
- Discover APIs uses the public APIs.guru directory to find API descriptions and specifications. An API appearing in that directory is not a guarantee that it is free, currently available, or usable without authentication.
- The request tester currently supports GET requests only.
- A local MySQL server is required for saving, viewing, and removing saved API records. An internet connection is required for live API discovery and requests.
- **DNS rebinding caveat:** `validate_request_url()` resolves hostnames with `socket.getaddrinfo()` before `requests` opens a socket. It does not pin the resolved IP at connection time, so a malicious DNS server with a very short TTL could still rebind between validation and connection.
- **Per-hop timeouts:** HTTP request timeouts apply to each redirect hop (up to 6 total requests across 5 redirects) rather than as a single combined wall-clock deadline.
- **Automated test scope:** Tests run offline with mocked HTTP, DNS, and MySQL rather than exercising live external APIs, a real MySQL server, or an interactive Tkinter main loop.

## Python Concepts Demonstrated

- **Lists, dictionaries, sets, and tuples:** Used throughout the backend—for example, API dictionaries and category lists in `functions/catalogue.py` and `functions/api_directory.py`, `ALLOWED_HTTP_METHODS` (`set`) and `seen_keys` (`set` of deduplication `tuple` keys) in `functions/api_directory.py` and `functions/catalogue.py`, and `SUPPORTED_METHODS = ("GET",)` plus `REQUIRED_API_FIELDS` (`tuple`) in `functions/api_tester.py` and `functions/database.py`.
- **Generators using `yield`:** `iter_catalogue_apis()` and `iter_apis_by_category()` in `functions/catalogue.py` yield validated `CatalogAPI` objects and filtered entries on demand.
- **Lambda functions:** `group_apis_by_category()` in `functions/catalogue.py` uses a `lambda` key function to sort APIs alphabetically by name within each category.
- **Classes and inheritance:** `functions/models.py` defines the base class `APIResource` and two subclasses, `CatalogAPI(APIResource)` and `SavedAPI(APIResource)`, using `super().__init__()` and `super().to_dict()` to handle catalogue entries and MySQL rows consistently.
- **Custom decorator:** `functions/decorators.py` defines `@log_execution` using `functools.wraps` and `time.perf_counter()` to log function execution time and exception types (without logging arguments or credentials), applied in `functions/catalogue.py`, `functions/database.py`, and `functions/api_tester.py`.
- **Exception handling:** Targeted `try`/`except` blocks catch `requests.exceptions` (including custom `SafeRedirectError` and `ResponseTooLargeError` subclasses) in `functions/http_client.py`, `functions/api_directory.py`, and `functions/api_tester.py`, `pymysql.Error` and `IntegrityError` in `functions/database.py`, and `OSError`/`ValueError` in `functions/catalogue.py` and `functions/utils.py`.
- **Regular expressions and standard-library validation:** `functions/validators.py` combines `urllib.parse`, `ipaddress`, `socket.getaddrinfo()`, and compiled regexes (`HOSTNAME_LABEL_REGEX`, `HEADER_NAME_REGEX`, plus `URL_REGEX` exported for `models.py`) to validate URLs, hosts, IPs, and headers; `functions/catalogue.py` uses `re.search()` to extract rate-limit notes.
- **Logging:** `functions/logger.py` configures Python's standard `logging` module (`configure_logger()` and `get_logger()`) to log events to the console and `data/lookupapi.log`.
- **Functions and functional decomposition:** The backend is split into small single-purpose functions across `main.py` and the ten modules in `functions/`.
- **External API integration:** `functions/api_directory.py` fetches live data from `https://api.apis.guru/v2/list.json` and OpenAPI spec URLs, and `functions/api_tester.py` sends real `GET` requests to public APIs through the shared `safe_http_get()` helper in `functions/http_client.py`.
- **Database integration:** `functions/database.py` validates `.env` credentials loaded with `python-dotenv`, connects with `utf8mb4` and 10-second timeouts, and runs parameterized MySQL `SELECT`, `INSERT`, and `DELETE` queries with `PyMySQL`.

## Testing

The repository includes **77 offline automated unit and integration tests** across **7 files** using Python's built-in `unittest` and `unittest.mock` modules:

| Test File | Tests | What It Covers |
|---|---:|---|
| `tests/test_core.py` | 3 | Smoke tests for `is_valid_url()`, `format_example_endpoint()`, and `search_apis()` |
| `tests/test_validators.py` | 13 | Valid/invalid URLs and ports, embedded credentials, IPv4/IPv6 SSRF, DNS checks, and header CR/LF validation |
| `tests/test_api_directory.py` | 11 | APIs.guru payload parsing and caching, malformed payloads, OpenAPI endpoint extraction, unsafe spec URLs, and download limits |
| `tests/test_api_tester.py` | 14 | GET execution, HTTP 404/429 errors, timeouts, connection errors, redirect safety/loops/limits, cross-origin header allowlist, bounded streaming, and JSON formatting/truncation |
| `tests/test_database.py` | 23 | `.env` config and port validation, charset/timeouts, structured DB results, duplicate/not-found/error handling, rollback/cleanup resilience, activity-log error isolation, and Saved APIs UI feedback |
| `tests/test_discover_async.py` | 7 | Background directory and OpenAPI workers, `after()` polling, stale-request and navigation guards, and no-Tkinter-in-worker checks |
| `tests/test_integration.py` | 6 | Discover → details → save → fetch → remove pipeline, catalogue → tester → response panel, DNS-resolved private-IP redirect rejection, tester worker exception recovery, security failure badges, and activity-log persistence |

Run the full test suite from the project root (with the virtual environment activated, or using `./venv/bin/python`):

```bash
python -m unittest discover -s tests -v
```

*(Note: All 77 tests run offline using mocked HTTP, DNS, and MySQL plus lightweight UI stubs. They do not cover live external HTTP requests, a live MySQL server, or full interactive Tkinter GUI event loops.)*

## Database

Saved APIs are stored in a MySQL database named `lookupapis` with a single table called `apis` defined in `schema.sql`:

| Column | Type | Description |
|---|---|---|
| `api_id` | `INT AUTO_INCREMENT PRIMARY KEY` | Unique ID generated for each saved API |
| `name` | `VARCHAR(100) NOT NULL UNIQUE` | API name (prevents saving duplicate names) |
| `category` | `VARCHAR(50) NOT NULL` | Category label (defaults to `General` when missing) |
| `description` | `TEXT NOT NULL` | Short summary of the API |
| `endpoint_url` | `VARCHAR(500) NOT NULL` | Base URL or endpoint URL of the API |
| `documentation_url` | `VARCHAR(500) NOT NULL` | Link to the API's documentation |
| `http_method` | `VARCHAR(10) NOT NULL DEFAULT 'GET'` | Primary HTTP method |
| `requires_auth` | `TINYINT(1) NOT NULL DEFAULT 0` | Whether authentication is required (`0` or `1`) |

## Acknowledgements

- **Acknowledgements:** Thanks to [APIs.guru](https://apis.guru/) for the public OpenAPI directory, the providers of the 15 public APIs included in `data/verified_free_apis.json`, and the maintainers of CustomTkinter, Requests, PyMySQL, and python-dotenv.
- **Author:** Ahmad Sbai ([unknownahmad](https://github.com/unknownahmad/lookupAPI))
