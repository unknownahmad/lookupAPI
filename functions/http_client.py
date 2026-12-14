from urllib.parse import urljoin, urlparse

import requests

from functions.validators import validate_request_url

MAX_REDIRECTS = 5
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})

# Cross-origin redirects only retain non-credential request metadata headers.
CROSS_ORIGIN_SAFE_HEADERS = frozenset(
    {
        "accept",
        "accept-encoding",
        "accept-language",
        "cache-control",
        "user-agent",
    }
)

# Streamed download chunk size and per-consumer response size caps (in bytes).
READ_CHUNK_SIZE = 8192  # 8 KiB
MAX_API_TESTER_RESPONSE_BYTES = 1 * 1024 * 1024  # 1 MiB for interactive API responses
MAX_OPENAPI_SPEC_BYTES = 5 * 1024 * 1024  # 5 MiB for OpenAPI / Swagger specifications
MAX_API_DIRECTORY_BYTES = 20 * 1024 * 1024  # 20 MiB for the APIs.guru catalog JSON


class SafeRedirectError(requests.exceptions.RequestException):
    """Raised when an HTTP redirect target is unsafe, malformed, looped, or exceeds limits."""

    def __init__(self, reason, message, url=""):
        super().__init__(message)
        self.reason = reason
        self.url = url


class ResponseTooLargeError(requests.exceptions.RequestException):
    """Raised when a streamed HTTP response exceeds the configured byte limit."""

    def __init__(self, max_bytes, message=None):
        self.reason = "Response Too Large"
        self.max_bytes = max_bytes
        if message is None:
            message = f"Response exceeded the maximum allowed download size of {max_bytes:,} bytes."
        super().__init__(message)


def get_url_origin(url):
    """Return normalized (scheme, hostname, port) origin tuple for a URL."""
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    hostname = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, hostname, port


def filter_cross_origin_headers(headers):
    """Keep only allowlisted safe headers when redirecting across origins."""
    if not isinstance(headers, dict):
        return None
    filtered = {
        key: value
        for key, value in headers.items()
        if str(key).strip().lower() in CROSS_ORIGIN_SAFE_HEADERS
    }
    return filtered or None


def _get_header_case_insensitive(headers, target_name):
    """Read a response header case-insensitively."""
    if not headers:
        return ""
    target_lower = target_name.lower()
    for key, value in headers.items():
        if str(key).lower() == target_lower:
            return str(value or "").strip()
    return ""


def _parse_content_length(headers):
    """Parse Content-Length as a non-negative integer when present and valid."""
    raw = _get_header_case_insensitive(headers, "content-length")
    if not raw:
        return None
    try:
        length = int(raw)
    except ValueError:
        return None
    return length if length >= 0 else None


def close_response(response):
    """Close an HTTP response quietly if it supports closing."""
    close_fn = getattr(response, "close", None)
    if callable(close_fn):
        close_fn()


def read_bounded_bytes(response, max_bytes, chunk_size=READ_CHUNK_SIZE):
    """Read streamed response bytes incrementally, aborting and closing if max_bytes is exceeded."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        close_response(response)
        raise ValueError("max_bytes must be a positive integer.")

    try:
        content_length = _parse_content_length(getattr(response, "headers", None))
        if content_length is not None and content_length > max_bytes:
            raise ResponseTooLargeError(max_bytes)

        chunks = []
        total_bytes = 0
        # iter_content yields decompressed bytes when requests/urllib3 decodes transfer encodings.
        for chunk in response.iter_content(chunk_size=chunk_size):
            if not chunk:
                continue
            if isinstance(chunk, str):
                chunk_bytes = chunk.encode("utf-8")
            elif isinstance(chunk, (bytes, bytearray, memoryview)):
                chunk_bytes = bytes(chunk)
            else:
                chunk_bytes = bytes(chunk)

            total_bytes += len(chunk_bytes)
            if total_bytes > max_bytes:
                raise ResponseTooLargeError(max_bytes)
            chunks.append(chunk_bytes)

        return b"".join(chunks)
    finally:
        close_response(response)


def read_bounded_text(response, max_bytes, chunk_size=READ_CHUNK_SIZE):
    """Read streamed response content up to max_bytes and decode it into text."""
    encoding = getattr(response, "encoding", None)
    raw_bytes = read_bounded_bytes(response, max_bytes=max_bytes, chunk_size=chunk_size)
    if not isinstance(encoding, str) or not encoding.strip():
        encoding = "utf-8"
    try:
        return raw_bytes.decode(encoding, errors="replace")
    except LookupError:
        return raw_bytes.decode("utf-8", errors="replace")


def safe_http_get(
    url,
    *,
    params=None,
    headers=None,
    timeout=15,
    max_redirects=MAX_REDIRECTS,
    request_func=requests.get,
    validate_initial_url=True,
):
    """Perform a streamed HTTP GET while validating every redirect hop before following it."""
    if validate_initial_url:
        is_valid, validated_or_err = validate_request_url(url)
        if not is_valid:
            raise SafeRedirectError("Invalid URL", validated_or_err, url=str(url or ""))
        current_url = validated_or_err
    else:
        current_url = url

    current_params = params
    current_headers = dict(headers) if isinstance(headers, dict) else headers
    visited_urls = {current_url}
    redirects_followed = 0

    while True:
        response = request_func(
            current_url,
            params=current_params,
            headers=current_headers,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )
        status_code = getattr(response, "status_code", None)
        if response is None or isinstance(status_code, bool) or not isinstance(status_code, int):
            close_response(response)
            raise requests.exceptions.RequestException(
                "Received unexpected HTTP response without a valid status code."
            )

        if status_code not in REDIRECT_STATUS_CODES:
            return response

        location = _get_header_case_insensitive(getattr(response, "headers", None), "location")
        if not location:
            close_response(response)
            raise SafeRedirectError(
                "Redirect Error",
                f"HTTP {status_code} redirect response is missing a Location header.",
                url=current_url,
            )

        next_url = urljoin(current_url, location)
        is_valid_next, validated_next_or_err = validate_request_url(next_url)
        if not is_valid_next:
            close_response(response)
            raise SafeRedirectError(
                "Unsafe Redirect",
                f"Blocked unsafe redirect destination: {validated_next_or_err}",
                url=next_url,
            )

        if validated_next_or_err in visited_urls:
            close_response(response)
            raise SafeRedirectError(
                "Redirect Loop",
                "Redirect loop detected while following HTTP redirects.",
                url=validated_next_or_err,
            )

        if redirects_followed >= max_redirects:
            close_response(response)
            raise SafeRedirectError(
                "Too Many Redirects",
                f"Exceeded maximum redirect limit of {max_redirects}.",
                url=validated_next_or_err,
            )

        if get_url_origin(current_url) != get_url_origin(validated_next_or_err):
            current_headers = filter_cross_origin_headers(current_headers)

        close_response(response)
        current_url = validated_next_or_err
        current_params = None
        visited_urls.add(current_url)
        redirects_followed += 1
