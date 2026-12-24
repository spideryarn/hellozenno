"""URL encoding and decoding utilities."""

import ipaddress
import socket
import urllib.parse

import requests
from flask import request, g
from loguru import logger
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.util.connection import create_connection

from utils.exceptions import UserFacingError


class SSRFValidationError(UserFacingError):
    """Raised when we refuse to fetch a URL."""


# Public IPv6 addresses are all in here. Anything outside it is either not public or a way
# to write an IPv4 address (mapped, NAT64), which could be a private one.
_IPV6_GLOBAL_UNICAST = ipaddress.ip_network("2000::/3")
# These are inside it, but carry an IPv4 address too: Teredo and 6to4
_IPV6_TUNNELS = [ipaddress.ip_network(n) for n in ("2001::/32", "2002::/16")]


def is_public_ip(ip_str: str) -> bool:
    """Is this an address on the public internet? Anything we can't parse is not."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.version == 6 and (
        ip not in _IPV6_GLOBAL_UNICAST or any(ip in net for net in _IPV6_TUNNELS)
    ):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _connect_to_public_address(conn) -> socket.socket:
    """Open a urllib3 connection's socket, but only to a public address.

    Checking here, on the addresses about to be connected to, leaves no gap between the
    check and the connection in which the name could resolve to something else. TLS still
    verifies the certificate against the original hostname.
    """
    addresses = list(
        dict.fromkeys(
            info[4][0]
            for info in socket.getaddrinfo(
                conn.host, conn.port, type=socket.SOCK_STREAM
            )
        )
    )
    if not all(is_public_ip(address) for address in addresses):
        logger.warning(f"Refused to connect to {conn.host}: resolves to {addresses}")
        raise SSRFValidationError("That address is not on the public internet")

    error = OSError(f"No addresses found for {conn.host}")
    for address in addresses:
        try:
            return create_connection(
                (address, conn.port),
                conn.timeout,
                source_address=conn.source_address,
                socket_options=conn.socket_options,
            )
        except OSError as e:
            error = e
    raise error


class _PublicHTTPConnection(HTTPConnection):
    _new_conn = _connect_to_public_address


class _PublicHTTPSConnection(HTTPSConnection):
    _new_conn = _connect_to_public_address


class _PublicHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = _PublicHTTPConnection


class _PublicHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = _PublicHTTPSConnection


class _PublicAddressAdapter(requests.adapters.HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            "http": _PublicHTTPConnectionPool,
            "https": _PublicHTTPSConnectionPool,
        }


def fetch_public_url(
    url: str, *, headers: dict[str, str] | None = None, timeout: float = 15
) -> requests.Response:
    """Fetch a URL that a user gave us, if it is http(s) and on the public internet.

    Redirects are not followed: check `response.is_redirect`.

    Raises SSRFValidationError if we refuse, or requests.RequestException if it fails.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
        is_web_url = parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except ValueError:
        is_web_url = False
    if not is_web_url:
        raise SSRFValidationError("Enter a full web address, starting with http:// or https://")

    with requests.Session() as session:
        # A proxy would make the connection for us, to an address we never see
        session.trust_env = False
        session.mount("http://", _PublicAddressAdapter())
        session.mount("https://", _PublicAddressAdapter())
        return session.get(url, headers=headers, timeout=timeout, allow_redirects=False)


def wordform_page_path(target_language_code: str, wordform: str) -> str:
    """The path of a word's page, which is in the frontend."""
    language, word = (
        urllib.parse.quote(part, safe="") for part in (target_language_code, wordform)
    )
    return f"/language/{language}/wordform/{word}"


def fix_url_encoding(url_part):
    """
    Fix URL encoding issues with non-Latin characters.

    This handles the case where a URL part might be double-encoded
    or encoded with the wrong charset.

    Args:
        url_part (str): The URL part to fix

    Returns:
        str: The properly decoded URL part
    """
    # If the URL part contains percent-encoded sequences that might be double-encoded
    if "%25" in url_part:
        # URL is double-encoded, decode it once
        return urllib.parse.unquote(url_part)

    # If the URL part contains percent-encoded sequences
    if "%" in url_part:
        try:
            # Try to decode as UTF-8
            return urllib.parse.unquote(url_part)
        except UnicodeDecodeError:
            # If that fails, try the Latin-1 to UTF-8 conversion
            return url_part.encode("iso-8859-1").decode("utf-8", errors="replace")

    return url_part


def decode_url_params():
    """
    Decode URL path and query parameters to handle Unicode characters properly.

    This function is designed to be used as a Flask before_request middleware.
    It intercepts all requests and fixes URL encoding issues with non-Latin characters.
    """
    # Store the original URL for logging
    g.original_url = request.path

    # Check if the URL contains percent-encoded sequences
    if "%" in request.path:
        # Fix URL encoding
        decoded_path = fix_url_encoding(request.path)
        if decoded_path != request.path:
            logger.info(f"Fixed URL encoding: {request.path} -> {decoded_path}")
            request.path = decoded_path
