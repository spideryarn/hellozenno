"""The weekly reminder (scripts/check_claude_model.py), against a saved copy of
Anthropic's deprecations page."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import check_claude_model as check  # noqa: E402

PAGE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "model_deprecations_page.md"
).read_text()

NEWEST_ROW = "| claude-sonnet-5-6 | Active |"
assert NEWEST_ROW in PAGE


def test_newest_active_model_needs_nothing():
    assert check.find_problem(PAGE, "claude-sonnet-5-6") is None


def test_newer_active_sonnet_is_reported():
    problem = check.find_problem(PAGE, "claude-sonnet-5")
    assert problem and "`claude-sonnet-5-6`" in problem
    assert "June 30, 2027" in problem


@pytest.mark.parametrize("state", ["Legacy", "Deprecated", "Retired"])
def test_our_model_no_longer_active_is_reported(state):
    page = PAGE.replace(NEWEST_ROW, f"| claude-sonnet-5-6 | {state} |")
    problem = check.find_problem(page, "claude-sonnet-5-6")
    assert problem and state in problem


def test_newer_sonnet_that_is_not_active_is_not_suggested():
    page = PAGE.replace(NEWEST_ROW, "| claude-sonnet-5-6 | Deprecated |")
    assert check.find_problem(page, "claude-sonnet-5-5") is None


def test_versions_are_compared_as_numbers():
    page = PAGE.replace(
        NEWEST_ROW, "| claude-sonnet-5-10 | Active | N/A | later |\n" + NEWEST_ROW
    )
    problem = check.find_problem(page, "claude-sonnet-5-6")
    assert problem and "`claude-sonnet-5-10`" in problem


def test_row_without_its_leading_pipe_is_still_read():
    page = PAGE.replace(
        NEWEST_ROW, "claude-sonnet-5-7 | Active | N/A | later |\n" + NEWEST_ROW
    )
    problem = check.find_problem(page, "claude-sonnet-5-6")
    assert problem and "`claude-sonnet-5-7`" in problem


@pytest.mark.parametrize(
    "page",
    [
        "",
        "<html><body>Moved</body></html>",
        # Table gone, renamed column, table cut short, unknown state, odd name
        PAGE.replace("API model name", "Model"),
        PAGE.replace("Current state", "Status"),
        PAGE[: PAGE.index(NEWEST_ROW)],
        PAGE.replace(NEWEST_ROW, "| claude-sonnet-5-6 | Resting |"),
        PAGE.replace(NEWEST_ROW, "| claude-sonnet-5-6 |"),
        PAGE.replace("| claude-sonnet-5-5 |", "| claude-sonnet-five |"),
        PAGE.replace("| claude-sonnet-5-5 |", "| [claude-sonnet-5-5](/x) |"),
        PAGE.replace("| claude-sonnet-5-5 |", "| Claude Sonnet 5.5 |"),
        PAGE.replace("| claude-sonnet-5-5 |", "|||||\n| claude-sonnet-5-5 |"),
        PAGE.replace("| :---- | :---- | :---- | :---- |\n", "", 1),
        PAGE.replace("| claude-sonnet-5-5 |", "| claude-sonnet-5-6 |"),  # twice
    ],
)
def test_broken_page_is_an_error_not_all_clear(page):
    assert page != PAGE
    with pytest.raises(check.PageError):
        check.find_problem(page, "claude-sonnet-5-6")


def test_our_model_missing_from_the_page_is_an_error():
    with pytest.raises(check.PageError, match="claude-sonnet-77"):
        check.find_problem(PAGE, "claude-sonnet-77")


class FakeGh:
    def __init__(self, open_issues):
        self.open_issues = open_issues
        self.writes: list[tuple] = []

    def __call__(self, method, path, fields=None):
        if method == "GET":
            assert "state=open" in path and "creator=github-actions[bot]" in path
            return json.loads(json.dumps(self.open_issues))
        self.writes.append((method, path, fields))
        return {}


def test_opens_an_issue_when_there_is_none():
    gh = FakeGh([{"number": 3, "title": "Something else", "body": "x"}])
    check.report("new text", gh)
    assert gh.writes == [
        ("POST", "issues", {"title": check.ISSUE_TITLE, "body": "new text"})
    ]


def test_updates_the_open_issue_and_comments_so_people_are_notified():
    gh = FakeGh([{"number": 7, "title": check.ISSUE_TITLE, "body": "old text"}])
    check.report("new text", gh)
    assert gh.writes == [
        ("PATCH", "issues/7", {"body": "new text"}),
        ("POST", "issues/7/comments", {"body": "new text"}),
    ]


def test_says_nothing_when_the_open_issue_is_already_right():
    gh = FakeGh([{"number": 7, "title": check.ISSUE_TITLE, "body": "same\r\ntext\n"}])
    check.report("same\ntext", gh)
    assert gh.writes == []
