"""Fails any test that tries to reach a server other than this machine.

The attempt is blocked, and also remembered, because our code often catches a failed request and
carries on. A test that really needs the network is marked `@pytest.mark.uses_network`.

This sees every connection made from Python, whichever library makes it, but not one made by another
program (e.g. ffmpeg), by a C library (e.g. psycopg2, which conftest.py keeps on localhost), or while
Python is exiting.
"""

import ipaddress
import socket
import sys

import pytest

_attempts: list[str] = []  # never cleared
_reported = 0  # how many of them we have failed a test for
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
    ip = getattr(ip, "ipv4_mapped", None) or ip  # ::ffff:127.0.0.1
    return host.lower().rstrip(".") in ("", "localhost") or (
        ip is not None and ip.is_loopback
    )


def _audit(event: str, args: tuple) -> None:
    if _network_allowed:
        return
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if not isinstance(address, tuple):  # a Unix socket, or already connected
            return
        host = address[0]
    elif event in (
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
    ):
        host = args[0]
    elif event == "socket.getnameinfo":
        host = args[0][0]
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


def _new_attempts() -> str:
    """The hosts tried since the last call, or an empty string."""
    global _reported
    new = _attempts[_reported:]
    _reported += len(new)
    return ", ".join(sorted(set(new)))


# conftest.py imports the hooks below, which is what registers them


def pytest_collection_finish():
    if hosts := _new_attempts():
        pytest.exit(f"Tried to reach {hosts} while importing the tests", returncode=1)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    global _network_allowed
    _network_allowed = item.get_closest_marker("uses_network") is not None
    try:
        return (yield)
    finally:
        _network_allowed = False


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown():
    """Checks after every fixture has finished, as they can use the network too."""
    result = yield
    if hosts := _new_attempts():
        pytest.fail(f"Tried to reach {hosts}", pytrace=False)
    return result


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    """Any attempt fails the run, even after the last test, or in a test marked xfail."""
    if _attempts and session.exitstatus == pytest.ExitCode.OK:
        print(f"\nTried to reach {', '.join(sorted(set(_attempts)))}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
