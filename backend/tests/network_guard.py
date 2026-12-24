"""Fails any test that tries to reach a server other than this machine.

The attempt is blocked, and also remembered, because our code often catches a failed request and
carries on. A test that really needs the network is marked `@pytest.mark.uses_network`.

This sees every connection made from Python, whichever library makes it, but not one made by another
program (e.g. ffmpeg) or by a C library (e.g. psycopg2, which conftest.py keeps on localhost).
"""

import ipaddress
import socket
import sys

import pytest

_attempts: list[str] = []
_network_allowed = False


class NetworkBlockedError(OSError):
    """A test tried to reach another server."""


def _as_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        # Unlike ipaddress, this knows the older spellings, e.g. 2130706433 for 127.0.0.1
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except OSError:
        pass
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _is_this_machine(host: str) -> bool:
    ip = _as_ip(host)
    return host in ("", "localhost") or (ip is not None and ip.is_loopback)


def _audit(event: str, args: tuple) -> None:
    if _network_allowed:
        return
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if not isinstance(address, tuple):  # a Unix socket, or already connected
            return
        host = address[0]
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        host = args[0]
    else:
        return

    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if host is None or _is_this_machine(host):
        return
    if event == "socket.getaddrinfo" and _as_ip(host):
        return  # nothing to look up, so nothing is sent
    _attempts.append(host)
    raise NetworkBlockedError(f"Tests must not use the network, but tried {host}")


sys.addaudithook(_audit)


def take_attempts() -> list[str]:
    """The hosts tried since the last call."""
    attempts = _attempts[:]
    _attempts.clear()
    return attempts


@pytest.fixture(autouse=True)
def no_network(request):
    global _network_allowed
    _network_allowed = request.node.get_closest_marker("uses_network") is not None
    yield
    _network_allowed = False
    if attempts := take_attempts():
        pytest.fail(f"Tried to reach {', '.join(sorted(set(attempts)))}", pytrace=False)
