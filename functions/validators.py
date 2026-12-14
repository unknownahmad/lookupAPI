import ipaddress
import re
import socket
from urllib.parse import urlparse

URL_REGEX = re.compile(
    r"^https?://"
    r"(?:localhost|(?:\d{1,3}\.){3}\d{1,3}|"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+)"
    r"(?::\d{1,5})?"
    r"(?:[/?#][^\s]*)?$",
    re.IGNORECASE,
)

HEADER_NAME_REGEX = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
HOSTNAME_LABEL_REGEX = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
LOCALHOST_HOSTNAMES = frozenset(
    {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
)


def _is_public_ip(ip_obj):
    """Return True only when an IP address is globally routable and public."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return bool(
        ip_obj.is_global
        and not any(
            (
                ip_obj.is_private,
                ip_obj.is_loopback,
                ip_obj.is_link_local,
                ip_obj.is_multicast,
                ip_obj.is_reserved,
                ip_obj.is_unspecified,
            )
        )
    )


def _parse_ip_literal(hostname):
    """Parse an IPv4 or IPv6 literal hostname, returning None if not an IP literal."""
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        return None


def _is_valid_public_hostname(hostname):
    """Validate a public DNS hostname and reject single-label or numeric-TLD aliases."""
    if not hostname or len(hostname) > 253 or "." not in hostname:
        return False
    if (
        hostname in LOCALHOST_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
    ):
        return False

    labels = hostname.split(".")
    if any(not HOSTNAME_LABEL_REGEX.match(label) for label in labels):
        return False
    if labels[-1].isdigit():
        return False
    return True


def _validate_url_syntax_and_host(url):
    """Validate URL syntax, credentials, port range, and literal/hostname safety."""
    raw = "" if url is None else str(url)
    cleaned = raw.strip(" \t")
    if not cleaned:
        return False, "Request URL cannot be empty.", None, None, None
    if any(ch.isspace() for ch in cleaned):
        return False, "Request URL cannot contain spaces or newline characters.", None, None, None

    try:
        parsed = urlparse(cleaned)
        port = parsed.port
    except ValueError:
        return False, "Request URL contains an invalid port number.", None, None, None

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        return (
            False,
            "Please enter a valid URL starting with http:// or https:// and a host name.",
            None,
            None,
            None,
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "Request URL cannot contain embedded credentials.", None, None, None
    if port is not None and not (1 <= port <= 65535):
        return False, "Request URL port must be between 1 and 65535.", None, None, None

    host = parsed.hostname.lower().rstrip(".")
    if (
        host in LOCALHOST_HOSTNAMES
        or host.endswith(".localhost")
        or host.endswith(".local")
    ):
        return (
            False,
            "Request URL cannot target localhost or local network hostnames.",
            None,
            None,
            None,
        )

    effective_port = port or (443 if scheme == "https" else 80)
    ip_obj = _parse_ip_literal(host)
    if ip_obj is not None:
        if not _is_public_ip(ip_obj):
            return (
                False,
                "Request URL cannot target private, loopback, link-local, or non-public IP addresses.",
                None,
                None,
                None,
            )
        return True, cleaned, host, effective_port, True

    if not _is_valid_public_hostname(host):
        return (
            False,
            "Please enter a valid http:// or https:// URL with a public host name.",
            None,
            None,
            None,
        )

    return True, cleaned, host, effective_port, False


def is_valid_url(url):
    """Validate an http(s) URL syntax, credentials, port range, and non-local host rules."""
    ok, _, _, _, _ = _validate_url_syntax_and_host(url)
    return ok


def validate_request_url(url, resolve_dns=True):
    """Validate that a request URL is a public http(s) URL safe for outbound requests."""
    ok, result_or_err, host, effective_port, is_ip_literal = _validate_url_syntax_and_host(url)
    if not ok:
        return False, result_or_err

    if resolve_dns and not is_ip_literal:
        try:
            addrinfo = socket.getaddrinfo(host, effective_port, type=socket.SOCK_STREAM)
        except (socket.gaierror, OSError):
            return False, f"Could not resolve host name '{host}'."

        if not addrinfo:
            return False, f"Host name '{host}' did not resolve to any IP address."

        for entry in addrinfo:
            ip_str = entry[4][0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(ip_str)
            except ValueError:
                return False, f"Host name '{host}' resolved to an invalid IP address."
            if not _is_public_ip(resolved_ip):
                return (
                    False,
                    "Request URL resolves to a private, loopback, link-local, or non-public IP address.",
                )

    return True, result_or_err


def validate_request_headers(headers):
    """Clean and validate request headers using RFC header-name regex and newline checks."""
    clean_headers = {}
    if not isinstance(headers, dict):
        return True, clean_headers, ""

    for key, value in headers.items():
        raw_key = "" if key is None else str(key)
        raw_val = "" if value is None else str(value)

        if "\r" in raw_key or "\n" in raw_key or "\r" in raw_val or "\n" in raw_val:
            safe_name = raw_key.replace("\r", " ").replace("\n", " ").strip() or "<empty>"
            return (
                False,
                {},
                f"Invalid header '{safe_name}': header names and values cannot contain newline characters.",
            )

        clean_key = raw_key.strip(" \t")
        if not clean_key:
            continue

        if not HEADER_NAME_REGEX.match(clean_key):
            return (
                False,
                {},
                f"Invalid header name '{clean_key}': use valid HTTP header token characters only.",
            )
        clean_headers[clean_key] = raw_val

    return True, clean_headers, ""
