#!/usr/bin/env python3
"""Open or update one GitHub issue when our Claude model needs replacing.

Run weekly by .github/workflows/claude-model-check.yml. It reads Anthropic's public
deprecations page, so it needs no API key, and only the standard library.
See docs/reference/CLAUDE_MODELS.md.

    python3 scripts/check_claude_model.py            # just print the result
    python3 scripts/check_claude_model.py --report   # and open or update the issue

Exits non-zero if the page cannot be read or understood: that is never "all clear".
"""

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from config import CLAUDE_MODEL_NAME  # noqa: E402
from utils.claude_models import newest_sonnet, sonnet_version  # noqa: E402

PAGE_URL = "https://platform.claude.com/docs/en/about-claude/model-deprecations.md"
ISSUE_TITLE = "Claude model needs updating"
STATES = {"Active", "Legacy", "Deprecated", "Retired"}
COLUMNS = ["API model name", "Current state", "Deprecated", "Tentative retirement date"]


class PageError(Exception):
    """The deprecations page does not look the way we expect."""


def _parse_table(page: str) -> dict[str, tuple[str, str]]:
    """{model ID: (state, retirement date)} from the page's model status table."""
    rows = [
        (
            [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
            if line.strip()
            else None
        )
        for line in page.splitlines()
    ]
    if COLUMNS not in rows:
        raise PageError(f"no table with the columns {COLUMNS}")

    models = {}
    separator, *body = rows[rows.index(COLUMNS) + 1 :] or [None]
    if not separator or not all(re.fullmatch(":?-+:?", cell) for cell in separator):
        raise PageError(f"no |---| row under the header: {separator}")
    for row in body:
        if row is None:  # only a blank line ends the table
            break
        if len(row) != len(COLUMNS) or row[1] not in STATES:
            raise PageError(f"unexpected row in the model table: {row}")
        model = row[0]
        if not re.fullmatch(r"claude-[a-z0-9-]+", model) or model in models:
            raise PageError(f"unexpected or repeated model ID: {model!r}")
        if model.startswith("claude-sonnet-") and sonnet_version(model) is None:
            raise PageError(f"cannot read the version in {model!r}")
        models[model] = (row[1], row[3])
    return models


def find_problem(page: str, our_model: str) -> str | None:
    """The issue text if our model should be replaced, or None if all is well."""
    models = _parse_table(page)
    if our_model not in models:
        raise PageError(f"our model {our_model!r} is not in the model table")
    our_version = sonnet_version(our_model)
    if our_version is None:
        raise PageError(f"our model {our_model!r} is not a Sonnet we can compare")

    state, retirement = models[our_model]
    newest = newest_sonnet(m for m, (s, _) in models.items() if s == "Active")
    newer = newest if newest and (sonnet_version(newest) or ()) > our_version else None
    if state == "Active" and not newer:
        return None

    return "\n".join(
        [
            f"The app uses `{our_model}`.",
            "",
            f"- Its state is **{state}**. Retirement date: {retirement}.",
            f"- Newest active Sonnet: `{newest}`." if newest else "- No active Sonnet.",
            "",
            "To change it, follow `docs/reference/CLAUDE_MODELS.md`. Leave this issue "
            "open until then: a closed one is opened again the next week.",
            "",
            f"Source: {PAGE_URL}",
        ]
    )


def _gh(method: str, path: str, fields: dict | None = None):
    """Call this repo's GitHub API with the gh command that Actions provides."""
    result = subprocess.run(
        ["gh", "api", "-X", method, f"repos/{{owner}}/{{repo}}/{path}"]
        + (["--input", "-"] if fields else []),
        input=json.dumps(fields) if fields else None,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def report(body: str, gh: Callable = _gh) -> None:
    # Only issues this workflow opened: anybody can open one on a public repo.
    issues = gh("GET", "issues?state=open&creator=github-actions[bot]&per_page=100")
    issue = next((i for i in issues if i["title"] == ISSUE_TITLE), None)
    if issue is None:
        gh("POST", "issues", {"title": ISSUE_TITLE, "body": body})
    elif (issue["body"] or "").split() != body.split():
        gh("PATCH", f"issues/{issue['number']}", {"body": body})
        # An edit notifies nobody; a comment does.
        gh("POST", f"issues/{issue['number']}/comments", {"body": body})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()

    request = urllib.request.Request(PAGE_URL, headers={"User-Agent": "model-check"})
    with urllib.request.urlopen(request, timeout=30) as response:
        page = response.read().decode("utf-8")

    problem = find_problem(page, CLAUDE_MODEL_NAME)
    print(problem or f"{CLAUDE_MODEL_NAME} is active and is the newest active Sonnet.")
    if problem and args.report:
        report(problem)


if __name__ == "__main__":
    main()
