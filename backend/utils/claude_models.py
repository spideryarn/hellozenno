"""Reading Claude model IDs. Standard library only: scripts/check_claude_model.py
uses this in CI with nothing installed."""

import re
from collections.abc import Iterable

# claude-sonnet-5, claude-sonnet-5-6, claude-sonnet-4-5-20250929. The date is not
# part of the version. The older claude-3-7-sonnet style is deliberately not matched.
_SONNET_ID = re.compile(r"claude-sonnet-(\d{1,3})(?:-(\d{1,3}))?(?:-\d{8})?")


def sonnet_version(model_id: str) -> tuple[int, int] | None:
    """(5, 6) for claude-sonnet-5-6, (5, 0) for claude-sonnet-5, else None."""
    match = _SONNET_ID.fullmatch(model_id)
    return (int(match[1]), int(match[2] or 0)) if match else None


def newest_sonnet(model_ids: Iterable[str]) -> str | None:
    versions = {
        model_id: version
        for model_id in model_ids
        if (version := sonnet_version(model_id))
    }
    return max(versions, key=lambda model_id: versions[model_id], default=None)


def model_label(model_id: str) -> str:
    """The name to show people: "Claude Sonnet 5.6"."""
    version = sonnet_version(model_id)
    if version is None:
        return model_id
    major, minor = version
    return f"Claude Sonnet {major}.{minor}" if minor else f"Claude Sonnet {major}"
