"""Where the server may be sent: pages it fetches, and redirects it returns."""

import socket
import threading
from io import BytesIO
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from tests.fixtures_for_tests import TEST_TARGET_LANGUAGE_CODE, create_test_sourcedir
from utils import url_utils
from utils.url_utils import (
    SSRFValidationError,
    fetch_public_url,
    is_public_ip,
    safe_redirect_target,
)

PUBLIC_IP = "93.184.215.14"


@pytest.fixture
def web_server():
    """A real server on loopback, that counts the requests it gets."""
    requests_seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests_seen.append((self.path, self.headers["Host"]))
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/page")
                self.end_headers()
                return
            self.send_response(404 if self.path == "/missing" else 200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<p>Γειά σου</p>".encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.requests_seen = requests_seen
    yield server
    server.shutdown()
    server.server_close()


def _resolve_to(monkeypatch, *answers):
    """Make each DNS lookup of a name give the next answer, then repeat the last."""
    real_getaddrinfo = socket.getaddrinfo
    remaining = list(answers)

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host != "example.test":
            return real_getaddrinfo(host, port, *args, **kwargs)
        ips = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def loopback_is_public(monkeypatch):
    """Let the test server stand in for a page on the internet."""
    monkeypatch.setattr(url_utils, "is_public_ip", lambda ip: ip == "127.0.0.1")


@pytest.mark.parametrize("ip", [PUBLIC_IP, "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(ip):
    assert is_public_ip(ip)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "0.0.0.0",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fe80::1%en0",
        "fec0::1",
        "fd00:ec2::254",  # cloud metadata
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:8.8.8.8",
        "64:ff9b::7f00:1",
        "64:ff9b:1::1",
        "100:0:0:1::1",
        "4000::1",
        "2001:0:7f00:1::",
        "240.0.0.1",
        "2002:7f00:1::",
        "not an address",
    ],
)
def test_other_addresses_are_refused(ip):
    assert not is_public_ip(ip)


@pytest.mark.parametrize(
    "url", ["", "example.com", "ftp://example.com/", "file:///etc/hosts", "http://"]
)
def test_only_http_urls_with_a_host_are_fetched(url):
    with pytest.raises(SSRFValidationError):
        fetch_public_url(url)


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "2130706433", "[::1]"])
def test_loopback_is_not_contacted(web_server, host, scheme):
    with pytest.raises(SSRFValidationError):
        fetch_public_url(f"{scheme}://{host}:{web_server.server_port}/page")
    assert web_server.requests_seen == []


def test_name_with_any_private_address_is_refused(web_server, monkeypatch):
    _resolve_to(monkeypatch, [PUBLIC_IP, "127.0.0.1"])

    with pytest.raises(SSRFValidationError):
        fetch_public_url(f"http://example.test:{web_server.server_port}/page")
    assert web_server.requests_seen == []


def test_connects_to_the_address_that_was_checked(web_server, monkeypatch):
    """The name must not be looked up again between the check and the connection."""
    monkeypatch.setattr(url_utils, "is_public_ip", lambda ip: ip == "127.0.0.1")
    _resolve_to(monkeypatch, ["127.0.0.1"], ["192.0.2.1"])

    response = fetch_public_url(f"http://example.test:{web_server.server_port}/page")

    assert response.text == "<p>Γειά σου</p>"
    assert web_server.requests_seen == [
        ("/page", f"example.test:{web_server.server_port}")
    ]


def test_a_changed_dns_answer_is_not_used(web_server, monkeypatch):
    monkeypatch.setattr(url_utils, "is_public_ip", lambda ip: ip == "127.0.0.2")
    _resolve_to(monkeypatch, ["127.0.0.2"], ["127.0.0.1"])

    # Nothing listens on the first address; the second is the server
    with pytest.raises(requests.RequestException):
        fetch_public_url(
            f"http://example.test:{web_server.server_port}/page", timeout=1
        )
    assert web_server.requests_seen == []


def test_proxy_settings_do_not_bypass_the_check(web_server, monkeypatch):
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{web_server.server_port}")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)

    with pytest.raises(SSRFValidationError):
        fetch_public_url("http://10.0.0.1/")
    assert web_server.requests_seen == []


def _create_from_url(client, db, url):
    sourcedir = create_test_sourcedir(db, return_dict=False)
    return client.post(
        f"/api/lang/sourcefile/{TEST_TARGET_LANGUAGE_CODE}/{sourcedir.slug}/create_from_url",
        json={"url": url},
    )


def test_create_from_url_makes_a_sourcefile(
    client, fixture_for_testing_db, web_server, loopback_is_public, monkeypatch
):
    seen = {}

    def fake_extract(html_content, **kwargs):
        seen["html"] = html_content
        return "Greeting", "Γειά σου", {}

    monkeypatch.setattr("views.sourcefile_api.extract_text_from_html", fake_extract)

    response = _create_from_url(
        client,
        fixture_for_testing_db,
        f"http://127.0.0.1:{web_server.server_port}/page",
    )

    assert response.status_code == 200
    assert response.get_json()["filename"] == "Greeting.txt"
    assert "Γειά σου" in seen["html"]


def test_create_from_url_refuses_a_private_address(
    client, fixture_for_testing_db, web_server
):
    response = _create_from_url(
        client,
        fixture_for_testing_db,
        f"http://127.0.0.1:{web_server.server_port}/page",
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "That address is not on the public internet"
    assert web_server.requests_seen == []


def test_create_from_url_does_not_follow_redirects(
    client, fixture_for_testing_db, web_server, loopback_is_public
):
    response = _create_from_url(
        client,
        fixture_for_testing_db,
        f"http://127.0.0.1:{web_server.server_port}/moved",
    )

    assert response.status_code == 400
    assert "redirect" in response.get_json()["error"]
    assert [path for path, _ in web_server.requests_seen] == ["/moved"]


def test_create_from_url_explains_a_page_that_cannot_be_fetched(
    client, fixture_for_testing_db, web_server, loopback_is_public
):
    response = _create_from_url(
        client,
        fixture_for_testing_db,
        f"http://127.0.0.1:{web_server.server_port}/missing",
    )

    assert response.status_code == 400
    assert response.get_json()["error"].startswith("Could not fetch that URL")


@pytest.mark.parametrize(
    "target", ["/", "/language/el/sources", "/a?b=c&d=/e#f", "/a?b=c\\d", "/[a"]
)
def test_paths_on_this_site_are_kept(target):
    assert safe_redirect_target(target) == target


@pytest.mark.parametrize(
    "target",
    [
        None,
        "",
        "relative",
        "https://example.com/",
        "//example.com/",
        "///example.com/",
        "/\\example.com/",
        "\\\\example.com/",
        "/\t/example.com/",
        "/\n/example.com/",
        "//[example.com/",
        "javascript:alert(1)",
    ],
)
def test_other_redirect_targets_become_the_fallback(target):
    assert safe_redirect_target(target, fallback="/home") == "/home"


@pytest.mark.parametrize(
    "target, location",
    [("/language/el/sources", "/language/el/sources"), ("/\\example.com/", "/")],
)
def test_auth_page_redirects_only_within_the_site(
    client, monkeypatch, target, location
):
    monkeypatch.setattr("views.auth_views.get_current_user", lambda: {"id": "1"})

    response = client.get("/auth/", query_string={"next": target})

    assert response.status_code == 302
    assert response.headers["Location"] == location


def test_upload_without_files_is_an_error_not_a_redirect(
    client, fixture_for_testing_db
):
    sourcedir = create_test_sourcedir(fixture_for_testing_db, return_dict=False)

    response = client.post(
        f"/api/lang/sourcedir/{TEST_TARGET_LANGUAGE_CODE}/{sourcedir.slug}/upload",
        headers={"Referer": "https://example.com/"},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "No files selected"


def test_upload_of_too_many_files_is_an_error(
    client, fixture_for_testing_db, monkeypatch
):
    monkeypatch.setattr("views.sourcedir_api.MAX_NUMBER_UPLOAD_FILES", 1)
    sourcedir = create_test_sourcedir(fixture_for_testing_db, return_dict=False)

    response = client.post(
        f"/api/lang/sourcedir/{TEST_TARGET_LANGUAGE_CODE}/{sourcedir.slug}/upload",
        data={"files[]": [(BytesIO(b"1"), "1.txt"), (BytesIO(b"2"), "2.txt")]},
    )

    assert response.status_code == 400
    assert "Maximum 1 files" in response.get_json()["error"]


def test_word_mp3_serves_only_files_in_the_app_folder(client, tmp_path):
    app_folder = tmp_path / "app"
    app_folder.mkdir()
    (app_folder / "word.mp3").write_bytes(b"inside")
    (tmp_path / "other.mp3").write_bytes(b"outside")
    client.application.root_path = str(app_folder)

    url = f"/api/lang/word/{TEST_TARGET_LANGUAGE_CODE}"
    assert client.get(f"{url}/word/mp3").data == b"inside"
    assert client.get(f"{url}/missing/mp3").status_code == 404
    assert client.get(f"{url}/..%2Fother/mp3").status_code == 404
