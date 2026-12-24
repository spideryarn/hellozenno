#!/usr/bin/env python3
"""Checks the live site after a deploy, in under a minute. Reads only, and costs nothing.

    python3 scripts/prod/check_live_site.py [--built-within MINUTES]

Needs only Python 3.9+, no virtualenv or .env file. Exits 1 if anything fails.

The one check that needs a login (that importing a web page refuses a private address) is skipped
unless HZ_ACCESS_TOKEN is set to a logged-in user's access token.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.hellozenno.com"
SITE = "https://www.hellozenno.com"

failures = 0


def fetch(url, method="GET", body=None, headers=None):
    """Return (status, headers, content). An error status is returned, not raised."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("User-Agent", "hellozenno-deploy-check")
    if data:
        request.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def check(name):
    """Run the decorated check now. It returns a note to print, and raises if it fails."""

    def run(function):
        global failures
        try:
            print(f"ok      {name}: {function()}")
        except Exception as error:
            failures += 1
            print(f"FAILED  {name}: {type(error).__name__}: {error}")

    return run


def expect(condition, problem):
    if not condition:
        raise AssertionError(problem)


parser = argparse.ArgumentParser()
parser.add_argument(
    "--built-within",
    type=int,
    default=120,
    metavar="MINUTES",
    help="fail if the live frontend was built longer ago than this (default 120)",
)
args = parser.parse_args()
fresh = f"deploycheck={int(time.time())}"  # so that no answer comes from a cache


@check("API healthy, and connected to its database")
def _():
    status, _, content = fetch(f"{API}/sys/health-check")
    health = json.loads(content)
    expect(status == 200, f"status {status}")
    expect(health["status"] == "healthy", f"it says {health['status']}")
    expect(health["database"]["connected"] is True, "no database connection")
    # Versions before December 2026 also gave the database's address
    expect("connection_info" not in health["database"], "this is the old API")
    return "yes, and it is not the version from before December 2026"


@check("Frontend is the new build")
def _():
    _, _, content = fetch(f"{SITE}/_app/version.json?{fresh}")
    built = int(json.loads(content)["version"]) / 1000
    minutes = (time.time() - built) / 60
    when = time.strftime("%d %b %Y %H:%M", time.localtime(built))
    expect(minutes <= args.built_within, f"built {when}, {minutes:.0f} minutes ago")
    return f"built {when}"


@check("API accepts calls from the site's own pages")
def _():
    _, headers, _ = fetch(f"{API}/api/lang/languages", headers={"Origin": SITE})
    allowed = headers.get("Access-Control-Allow-Origin")
    expect(allowed == SITE, f"allowed origin is {allowed}")
    return "yes"


# `pattern` shows that the page has its content, and isn't only an empty frame
for path, pattern in {
    "/": "Hello Zenno",
    "/languages": "Greek",
    "/language/el/lemmas": r"[1-9]\d* rows",
    "/language/el/sentences": r"[1-9]\d* rows",
    "/language/el/flashcards": "lashcard",
    "/auth?next=/languages": "assword",
    "/sitemap.xml": "sitemap-generated-",
}.items():

    @check(f"Page {path}")
    def _():
        joiner = "&" if "?" in path else "?"
        status, _, content = fetch(f"{SITE}{path}{joiner}{fresh}")
        expect(status == 200, f"status {status}")
        expect(re.search(pattern, content.decode()), f"'{pattern}' is not on it")
        return f"{len(content) // 1024} KB"


@check("Search leads to the word's page")
def _():
    _, _, content = fetch(f"{API}/api/lang/el/search/{urllib.parse.quote('καλός')}")
    path = json.loads(content)["redirect_url"]
    status, _, content = fetch(f"{SITE}{path}?{fresh}")
    page = content.decode()
    expect(status == 200, f"status {status}")
    expect("καλός" in page and "good" in page, "the word or its meaning is missing")
    return "καλός"


@check("A text opens, with words to click on")
def _():
    _, _, content = fetch(f"{API}/api/lang/sourcedir/el/sources")
    for folder in json.loads(content)["sources"]:
        folder_url = f"{API}/api/lang/sourcedir/el/{folder['slug']}"
        for file in json.loads(fetch(folder_url)[2])["sourcefiles"]:
            if not file["metadata"]["wordform_count"]:
                continue
            path = f"/language/el/source/{folder['slug']}/{file['slug']}/text"
            status, _, content = fetch(f"{SITE}{path}?{fresh}")
            expect(status == 200, f"{path}: status {status}")
            words = len(re.findall(r'class="[^"]*word-link', content.decode()))
            expect(words > 0, f"{path}: no words to click on")
            return f"{words} words"
    raise AssertionError("no text has any words")


@check("A saved recording plays")
def _():
    _, _, content = fetch(f"{API}/api/lang/sentence/el/sentences")
    recorded = [s["id"] for s in json.loads(content) if s["has_audio"]]
    expect(recorded, "no sentence has a recording")
    _, _, content = fetch(
        f"{API}/api/lang/sentence/el/{recorded[0]}/audio/variants?{fresh}"
    )
    variants = json.loads(content)
    expect(variants, f"sentence {recorded[0]} lists no recordings")
    status, headers, audio = fetch(f"{API}{variants[0]['url']}&{fresh}")
    expect(status == 200, f"status {status}")
    expect(headers.get_content_type() == "audio/mpeg", headers.get_content_type())
    expect(audio[:3] == b"ID3" or audio[:1] == b"\xff", "not an MP3")
    expect(len(audio) > 5000, f"only {len(audio)} bytes")
    return f"{len(audio) // 1024} KB MP3; {len(recorded)} Greek sentences have one"


# These name things that don't exist, so that if the login check were ever missing, they would still
# generate, fetch and cost nothing
for name, path, body in [
    ("make a word's audio", "lemma/el/deploy-check-no-such-word/audio/ensure", None),
    ("make a sentence's audio", "sentence/el/deploy-check-none/audio/ensure", None),
    (
        "import a web page",
        "sourcefile/el/deploy-check-none/create_from_url",
        {"url": "http://127.0.0.1/"},
    ),
]:

    @check(f"Logged-out visitors can't {name}")
    def _():
        status, _, _ = fetch(f"{API}/api/lang/{path}", method="POST", body=body)
        expect(status == 401, f"status {status}, expected 401")
        return "refused"


token = os.environ.get("HZ_ACCESS_TOKEN", "").strip()
if token:

    @check("Importing a web page refuses a private address")
    def _():
        _, _, content = fetch(f"{API}/api/lang/sourcedir/el/sources")
        slug = json.loads(content)["sources"][0]["slug"]
        for url in ("http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/"):
            status, _, content = fetch(
                f"{API}/api/lang/sourcefile/el/{slug}/create_from_url",
                method="POST",
                body={"url": url},
                headers={"Authorization": f"Bearer {token}"},
            )
            error = json.loads(content).get("error")
            expect(status == 400, f"{url}: status {status}, {error}")
            expect("not on the public internet" in error, f"{url}: {error}")
        return "refused"

else:
    print("SKIPPED Importing a web page refuses a private address: needs a login")

print(f"\n{failures} FAILED" if failures else "\nAll passed")
sys.exit(1 if failures else 0)
