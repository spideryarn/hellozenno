"""tests/network_guard.py fails a run that uses the network, even when the error is swallowed."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import network_guard

BACKEND_DIR = Path(__file__).resolve().parents[2]

HEADER = """
import socket
import pytest

def swallowed_request():
    try:
        socket.create_connection(("provider.invalid", 443), timeout=5)
    except OSError:
        pass
"""

IN_A_TEST = """
def test_it():
    swallowed_request()
"""

IN_A_FIXTURE_AFTER_THE_TEST = """
@pytest.fixture(scope="session", autouse=True)
def cleans_up():
    yield
    swallowed_request()

def test_it():
    pass
"""

WHILE_IMPORTING = """
swallowed_request()

def test_it():
    pass
"""

IN_A_TEST_EXPECTED_TO_FAIL = """
@pytest.fixture
def cleans_up():
    yield
    swallowed_request()

@pytest.mark.xfail
def test_it(cleans_up):
    assert False
"""

AFTER_A_SKIPPED_LIVE_TEST = """
@pytest.mark.uses_network
@pytest.mark.skip
def test_live():
    pass

def test_it():
    swallowed_request()
"""

ONLY_THIS_MACHINE = """
@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "2130706433", "::1"])
def test_it(host):
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((host, 1), timeout=5)
"""


@pytest.mark.parametrize(
    "code, passes",
    [
        (IN_A_TEST, False),
        (IN_A_FIXTURE_AFTER_THE_TEST, False),
        (WHILE_IMPORTING, False),
        (IN_A_TEST_EXPECTED_TO_FAIL, False),
        (AFTER_A_SKIPPED_LIVE_TEST, False),
        (ONLY_THIS_MACHINE, True),
    ],
)
def test_guard(code, passes, tmp_path):
    (tmp_path / "test_example.py").write_text(HEADER + code)
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.network_guard", "."],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(BACKEND_DIR)},
        capture_output=True,
        text=True,
    )
    output = run.stdout + run.stderr
    assert run.returncode == (0 if passes else 1), output
    assert ("Tried to reach provider.invalid" in output) == (not passes), output


def test_guard_is_on_for_this_suite(pytestconfig):
    hooks = pytestconfig.hook.pytest_runtest_teardown.get_hookimpls()
    assert network_guard.pytest_runtest_teardown in [hook.function for hook in hooks]
