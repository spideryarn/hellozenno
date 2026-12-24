#!/usr/bin/env python3
"""Checks the live site after a deploy, in under a minute. Reads only, and costs nothing.

    python3 scripts/prod/check_live_site.py [--built-within MINUTES] [--any-api] [--pages-only]

Needs only Python 3.9+, no virtualenv or .env file. Exits 1 if anything fails, or with
--pages-only 3 if every failure was because of the API.
For what needs a login, see the list in docs/plans/261224a_release_runbook.md.
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from html.parser import HTMLParser

API = "https://api.hellozenno.com"
SITE = "https://www.hellozenno.com"

failures = 0
api_failures = 0  # those of them that say nothing about the site's pages


class ApiProblem(Exception):
    pass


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


class Page(HTMLParser):
    """What a reader sees of a page: its text without spaces, as words in it may be links, and how many
    of its words lead to a word's page."""

    def __init__(self, content):
        super().__init__()
        self.text = ""
        self.words = 0
        self.hidden = None
        self.in_word = False
        self.feed(content.decode())

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "script", "style", "template"):
            self.hidden = self.hidden or tag
        elif tag == "a":
            attrs = dict(attrs)
            self.in_word = "word-link" in (attrs.get("class") or "").split() and bool(
                re.fullmatch(r"/language/el/wordform/[^/]+", attrs.get("href") or "")
            )

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
        elif tag == "a":
            self.in_word = False

    def handle_data(self, data):
        if self.hidden or not data.strip():
            return
        self.text += "".join(data.split())
        if self.in_word:
            self.words += 1
            self.in_word = False


def ask_api(path, pick=lambda answer: answer):
    """What `pick` takes from the API's answer, for checks that need it to know which page to open."""
    try:
        status, _, content = fetch(f"{API}{path}?{fresh}")
        expect(status == 200, f"status {status}")
        return pick(json.loads(content))
    except Exception as error:
        raise ApiProblem(f"{path}: {type(error).__name__}: {error}")


@contextmanager
def needs_api(needs):
    """If a page fails, see whether that is because the API doesn't give it what it needs.

    `needs` has the paths that the page asks, each with something to take from the answer. This finds an
    API that is down or has nothing, not every malformed answer. For those the page gets the blame, and
    the deploy puts the old frontend back, which does no harm.
    """
    try:
        yield
    except ApiProblem:
        raise
    except Exception:
        for path, pick in needs.items():
            if not ask_api(path, pick):
                raise ApiProblem(f"{path}: it has nothing for the page")
        raise


def check(name, page=False):
    """Run the decorated check now. It returns a note to print, and raises if it fails.

    `page` is for those that open the site's pages.
    """

    def run(function):
        global failures, api_failures
        if args.pages_only and not page:
            return
        try:
            print(f"ok      {name}: {function()}")
        except Exception as error:
            failures += 1
            api_failures += isinstance(error, ApiProblem)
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
parser.add_argument(
    "--any-api",
    action="store_true",
    help="accept the API from before December 2026, e.g. after rolling it back",
)
parser.add_argument(
    "--pages-only",
    action="store_true",
    help="only open the site's pages, to see whether a new frontend works",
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
    if args.any_api:
        return "yes"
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
    # What a browser asks before it lets a page make a recording
    status, headers, _ = fetch(
        f"{API}/api/lang/lemma/el/deploy-check-no-such-word/audio/ensure",
        method="OPTIONS",
        headers={
            "Origin": SITE,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    expect(status == 200, f"status {status}")
    allowed_headers = headers.get("Access-Control-Allow-Headers", "").lower()
    expect(
        "authorization" in [name.strip() for name in allowed_headers.split(",")],
        "it does not allow logged-in calls",
    )
    allowed = headers.get("Access-Control-Allow-Origin")
    expect(allowed == SITE, f"allowed origin is {allowed}")
    return "yes"


# What these pages ask the API. The other lists come straight from the database
NEEDS = {
    "sources": {"/api/lang/language_name/el": lambda answer: answer["name"]},
    "phrases": {"/api/lang/phrase/el/phrases": lambda answer: answer[0]["id"]},
    "flashcards": {
        "/api/lang/el/flashcards/landing": lambda answer: answer["language_name"]
    },
}

# `pattern` shows that the page has its content, and isn't only an empty frame
for path, pattern in {
    "/": "TryHelloZenno",
    "/languages": "Greek",
    "/language/el/sources": "NewSourceDirectory",
    "/language/el/lemmas": r"[1-9]\d*rows",
    "/language/el/wordforms": "WordformsinGreek",
    "/language/el/sentences": r"[1-9]\d*rows",
    "/language/el/phrases": r"[1-9]\d*rows",
    "/language/el/flashcards": "StartFlashcards",
    "/auth?next=/languages": "Password",
    "/sitemap.xml": "sitemap-generated-",
}.items():

    @check(f"Page {path}", page=True)
    def _():
        joiner = "&" if "?" in path else "?"
        with needs_api(NEEDS.get(path.split("/")[-1], {})):
            status, _, content = fetch(f"{SITE}{path}{joiner}{fresh}")
            expect(status == 200, f"status {status}")
            expect(re.search(pattern, Page(content).text), f"'{pattern}' is not on it")
        return f"{len(content) // 1024} KB"


def list_rows(page_data, name):
    """The rows a list page was sent. SvelteKit writes a page's data as one flat list per layout."""
    for node in json.loads(page_data)["nodes"]:
        data = (node or {}).get("data")
        if data and isinstance(data[0], dict) and name in data[0]:
            index = data[0][name]
            # Negative ones stand for undefined and such, and 0 is the page's data itself
            expect(type(index) is int and 0 < index < len(data), f"{name}: no value")
            rows = data[index]
            expect(isinstance(rows, list) and rows, f"{name}: no rows")
            expect(
                all(type(i) is int and 0 < i < len(data) for i in rows)
                and all(isinstance(data[i], dict) and "id" in data[i] for i in rows),
                f"{name}: these aren't rows",
            )
            return rows
    raise AssertionError(f"it was sent no '{name}'")


for name in ["sources", "lemmas", "wordforms", "sentences", "phrases"]:

    @check(f"The list of {name} has rows", page=True)
    def _():
        with needs_api(NEEDS.get(name, {})):
            status, _, content = fetch(f"{SITE}/language/el/{name}/__data.json?{fresh}")
            expect(status == 200, f"status {status}")
            return len(list_rows(content, name))


WORD = "καλός"
WORD_PAGE = f"/language/el/wordform/{urllib.parse.quote(WORD)}"


@check("Search leads to the word's page", page=True)
def _():
    path = f"/api/lang/el/search/{urllib.parse.quote(WORD)}"
    leads_to = ask_api(path, lambda answer: answer["redirect_url"])
    if leads_to != WORD_PAGE:
        raise ApiProblem(f"it leads to {leads_to}")
    return WORD


@check("A word's page opens", page=True)
def _():
    def has_the_word(answer):
        return "good" in ", ".join(answer["data"]["wordform_metadata"]["translations"])

    with needs_api(
        {f"/api/lang/word/el/wordform/{urllib.parse.quote(WORD)}": has_the_word}
    ):
        status, _, content = fetch(f"{SITE}{WORD_PAGE}?{fresh}")
        page = Page(content).text
        expect(status == 200, f"status {status}")
        expect(WORD in page and "good" in page, "the word or its meaning is missing")
    return WORD


@check("A text opens, with words to click on", page=True)
def _():
    folders = ask_api(
        "/api/lang/sourcedir/el/sources",
        lambda answer: [folder["slug"] for folder in answer["sources"]],
    )
    for folder in folders:
        files = ask_api(
            f"/api/lang/sourcedir/el/{folder}",
            lambda answer: [
                file["slug"]
                for file in answer["sourcefiles"]
                if file["metadata"]["wordform_count"]
            ],
        )
        for file in files:
            path = f"/language/el/source/{folder}/{file}/text"
            api_path = f"/api/lang/sourcefile/el/{folder}/{file}"
            needs = {
                f"{api_path}/text": lambda answer: (
                    answer["enhanced_text"] and answer["recognized_words"]
                ),
                f"{api_path}/status": lambda answer: answer["status"],
            }
            with needs_api(needs):
                status, _, content = fetch(f"{SITE}{path}?{fresh}")
                expect(status == 200, f"{path}: status {status}")
                words = Page(content).words
                expect(words > 0, f"{path}: no words to click on")
            return f"{words} words"
    raise ApiProblem("no text has any words")


@check("A sentence opens", page=True)
def _():
    slug, text = ask_api(
        "/api/lang/sentence/el/sentences",
        lambda answer: (answer[0]["slug"], "".join(answer[0]["text"].split())),
    )
    path = f"/language/el/sentence/{slug}"

    def has_the_sentence(answer):
        return "".join(answer["sentence"]["sentence"].split()) == text

    with needs_api({f"/api/lang/sentence/el/{slug}": has_the_sentence}):
        status, _, content = fetch(f"{SITE}{path}?{fresh}")
        expect(status == 200, f"{path}: status {status}")
        expect(text in Page(content).text, f"{path}: the sentence is not on it")
    return path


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
        status, headers, _ = fetch(
            f"{API}/api/lang/{path}", method="POST", body=body, headers={"Origin": SITE}
        )
        expect(status == 401, f"status {status}, expected 401")
        # Without this, a page couldn't read the refusal
        allowed = headers.get("Access-Control-Allow-Origin")
        expect(allowed == SITE, f"allowed origin is {allowed}")
        return "refused"


print(f"\n{failures} FAILED" if failures else "\nAll passed")
if args.pages_only and failures and failures == api_failures:
    sys.exit(3)
sys.exit(1 if failures else 0)
