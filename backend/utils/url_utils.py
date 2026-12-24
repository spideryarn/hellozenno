"""URL encoding and decoding utilities."""

import ipaddress
import os
import socket
import urllib.parse

import requests
from flask import request, g, url_for
from loguru import logger
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.util.connection import create_connection

from utils.exceptions import UserFacingError


class SSRFValidationError(UserFacingError):
    """Raised when we refuse to fetch a URL."""


# IPv6 ranges that carry an IPv4 address inside them, or are site-local. Python calls
# some of these global, but the address actually reached could be a private one.
_REFUSED_IPV6_NETWORKS = [
    ipaddress.ip_network(network)
    for network in (
        "::/96",  # IPv4-compatible
        "::ffff:0:0/96",  # IPv4-mapped
        "64:ff9b::/96",  # NAT64
        "2001::/32",  # Teredo
        "2002::/16",  # 6to4
        "fec0::/10",  # site-local
    )
]


def is_public_ip(ip_str: str) -> bool:
    """Is this an address on the public internet? Anything we can't parse is not."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.version == 6 and any(ip in network for network in _REFUSED_IPV6_NETWORKS):
        return False
    return ip.is_global and not ip.is_multicast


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


def safe_redirect_target(target: str | None, fallback: str = "/") -> str:
    """Return `target` if it is a path on this site, otherwise `fallback`."""
    # Browsers read a backslash as a slash, so "/\\host" would leave the site
    target = (target or "").replace("\\", "/")
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme or parsed.netloc:
        return fallback
    if not target.startswith("/") or target.startswith("//"):
        return fallback
    return target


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


def url_with_query(endpoint, _query_parameters=None, **kwargs):
    """Generate a URL with both path parameters and query parameters.

    This function extends Flask's url_for to handle query parameters separately.

    Args:
        endpoint: The endpoint to generate a URL for (can be a string or function)
        _query_parameters: A dictionary of query parameters to append
        **kwargs: Path parameters to pass to url_for

    Returns:
        str: The URL with both path and query parameters

    Example:
        url_with_query(wordforms_list, {'sort': 'frequency'}, target_language_code='el')
        # Returns "/lang/el/wordforms?sort=frequency"
    """
    base_url = url_for(endpoint, **kwargs)

    if not _query_parameters:
        return base_url

    query_string = urllib.parse.urlencode(_query_parameters)
    return f"{base_url}?{query_string}"


def load_vite_manifest():
    """Load the Vite manifest file for asset versioning."""
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Check both possible manifest locations
    manifest_paths = [
        os.path.join(root_dir, "static/build/.vite/manifest.json"),  # Original location
        os.path.join(root_dir, "static/build/manifest.json"),  # Copied location
    ]

    try:
        import json

        # Try each path in order
        for manifest_path in manifest_paths:
            if os.path.exists(manifest_path):
                with open(manifest_path, "r") as f:
                    logger.info(f"Loaded Vite manifest from {manifest_path}")
                    return json.load(f)

        # If we get here, neither file was found
        logger.warning(f"Vite manifest not found in any of: {manifest_paths}")
        return {}
    except Exception as e:
        logger.error(f"Error loading Vite manifest: {e}")
        return {}
