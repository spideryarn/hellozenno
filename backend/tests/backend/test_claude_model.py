"""What happens when Anthropic retires the Claude model we are configured to use.

These go through the real gjdutils code with a fake Anthropic client, so they check
the exceptions and arguments that the app really sees.
"""

from types import SimpleNamespace

import anthropic
import httpx
import pytest

from config import CLAUDE_MODEL_NAME
from utils import vocab_llm_utils
from utils.claude_models import model_label, newest_sonnet, sonnet_version

# Imported now because conftest swaps the module's own copy for a fake in every test.
from utils.vocab_llm_utils import generate_gpt_from_template


def _api_error(cls, status: int, error_type: str, message: str):
    response = httpx.Response(
        status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    )
    body = {"type": "error", "error": {"type": error_type, "message": message}}
    return cls(message, response=response, body=body)


def _not_found_with_body(body):
    error = _api_error(anthropic.NotFoundError, 404, "", "")
    error.body = body
    return error


def retired(model: str):
    # The wording the live API used on 2026-12-24.
    return _api_error(
        anthropic.NotFoundError,
        404,
        "not_found_error",
        f"model: {model} was not found. It was retired on 2026-06-15.",
    )


class FakeClient:
    """`errors` maps a model ID to the exception raised when it is called."""

    def __init__(self, listed=(), errors=None, list_error=None):
        self.errors = errors or {}
        self.listed = listed
        self.list_error = list_error
        self.called: list[str] = []
        self.times_listed = 0
        self.messages = SimpleNamespace(create=self._create)
        self.models = SimpleNamespace(list=self._list)

    def _create(self, model, **kwargs):
        self.called.append(model)
        if model in self.errors:
            raise self.errors[model]
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="hello")],
            model_dump=lambda: {"model": model},
        )

    def _list(self):
        self.times_listed += 1
        if self.list_error:
            raise self.list_error
        return [SimpleNamespace(id=model_id) for model_id in self.listed]


@pytest.fixture(autouse=True)
def _forget_replacement(monkeypatch):
    monkeypatch.setattr(vocab_llm_utils, "_replacement_model", None)


def _generate(client, **kwargs):
    return generate_gpt_from_template(
        client=client,
        prompt_template="Say hello",
        context_d={},
        response_json=False,
        **kwargs,
    )


def test_working_model_is_used_even_when_a_newer_one_exists():
    client = FakeClient(listed=["claude-sonnet-99"])
    _generate(client)
    assert client.called == [CLAUDE_MODEL_NAME]
    assert client.times_listed == 0


def test_retired_model_is_replaced_by_newest_sonnet_and_remembered():
    client = FakeClient(
        listed=["claude-opus-100", "claude-sonnet-98-2", "claude-sonnet-98-10"],
        errors={CLAUDE_MODEL_NAME: retired(CLAUDE_MODEL_NAME)},
    )
    out, extra = _generate(client)
    assert out == "hello"
    assert extra["model"] == "claude-sonnet-98-10"
    assert vocab_llm_utils._replacement_model == "claude-sonnet-98-10"

    _generate(client)
    assert client.called == [
        CLAUDE_MODEL_NAME,
        "claude-sonnet-98-10",
        "claude-sonnet-98-10",
    ]
    assert client.times_listed == 1


def test_client_passed_by_position_is_the_one_used():
    client = FakeClient(
        listed=["claude-sonnet-99"],
        errors={CLAUDE_MODEL_NAME: retired(CLAUDE_MODEL_NAME)},
    )
    generate_gpt_from_template(client, "Say hello", {}, False)
    assert client.called == [CLAUDE_MODEL_NAME, "claude-sonnet-99"]


def test_original_error_when_no_newer_sonnet():
    error = retired(CLAUDE_MODEL_NAME)
    client = FakeClient(
        listed=[CLAUDE_MODEL_NAME, "claude-sonnet-4-6", "claude-opus-100"],
        errors={CLAUDE_MODEL_NAME: error},
    )
    with pytest.raises(anthropic.NotFoundError) as caught:
        _generate(client)
    assert caught.value is error
    assert client.called == [CLAUDE_MODEL_NAME]


def test_original_error_when_models_cannot_be_listed():
    error = retired(CLAUDE_MODEL_NAME)
    client = FakeClient(
        errors={CLAUDE_MODEL_NAME: error},
        list_error=_api_error(
            anthropic.InternalServerError, 500, "api_error", "{oops}"
        ),
    )
    with pytest.raises(anthropic.NotFoundError) as caught:
        _generate(client)
    assert caught.value is error


def test_only_one_retry_and_a_failed_replacement_is_not_remembered():
    client = FakeClient(
        listed=["claude-sonnet-98", "claude-sonnet-99"],
        errors={
            CLAUDE_MODEL_NAME: retired(CLAUDE_MODEL_NAME),
            "claude-sonnet-99": retired("claude-sonnet-99"),
        },
    )
    with pytest.raises(anthropic.NotFoundError, match="claude-sonnet-99"):
        _generate(client)
    assert client.called == [CLAUDE_MODEL_NAME, "claude-sonnet-99"]
    assert vocab_llm_utils._replacement_model is None


@pytest.mark.parametrize(
    "error",
    [
        _api_error(
            anthropic.NotFoundError,
            404,
            "not_found_error",
            "Message Batch `msgbatch_x` not found.",
        ),
        _api_error(anthropic.NotFoundError, 404, "not_found_error", "Not found"),
        _api_error(
            anthropic.NotFoundError, 404, "other_error", f"model: {CLAUDE_MODEL_NAME}"
        ),
        # Not from the API itself, such as a proxy's 404
        _not_found_with_body({"error": "Not Found"}),
        _not_found_with_body("<html>Not Found</html>"),
        _not_found_with_body(None),
        retired(CLAUDE_MODEL_NAME + "-other"),
        _api_error(
            anthropic.BadRequestError,
            400,
            "invalid_request_error",
            f"model: {CLAUDE_MODEL_NAME} does not support this",
        ),
        _api_error(anthropic.RateLimitError, 429, "rate_limit_error", "slow down"),
        ValueError(f"model: {CLAUDE_MODEL_NAME}"),
    ],
)
def test_any_other_error_is_raised_untouched(error):
    client = FakeClient(listed=["claude-sonnet-99"], errors={CLAUDE_MODEL_NAME: error})
    with pytest.raises(type(error)) as caught:
        _generate(client)
    assert caught.value is error
    assert client.called == [CLAUDE_MODEL_NAME]
    assert client.times_listed == 0


def test_model_chosen_by_the_caller_is_never_swapped():
    client = FakeClient(
        listed=["claude-sonnet-99"],
        errors={"claude-opus-4-1": retired("claude-opus-4-1")},
    )
    with pytest.raises(anthropic.NotFoundError):
        _generate(client, model="claude-opus-4-1")
    assert client.called == ["claude-opus-4-1"]


@pytest.mark.parametrize(
    "ids, newest",
    [
        (["claude-sonnet-5-6", "claude-sonnet-5-10"], "claude-sonnet-5-10"),
        (["claude-sonnet-5", "claude-sonnet-5-6"], "claude-sonnet-5-6"),
        (["claude-sonnet-10", "claude-sonnet-9-9"], "claude-sonnet-10"),
        # A date at the end is not a version number.
        (["claude-sonnet-4-20250514", "claude-sonnet-4-5"], "claude-sonnet-4-5"),
        (["claude-sonnet-4-5-20250929", "claude-sonnet-4-6"], "claude-sonnet-4-6"),
        (["claude-3-7-sonnet-20250219", "claude-opus-5-6"], None),
        (["claude-sonnet-6-preview"], None),
        ([], None),
    ],
)
def test_newest_sonnet_compares_versions_as_numbers(ids, newest):
    assert newest_sonnet(ids) == newest
    assert newest_sonnet(list(reversed(ids))) == newest


def test_configured_model_is_a_sonnet_we_can_compare():
    assert sonnet_version(CLAUDE_MODEL_NAME) is not None


def test_model_label():
    assert model_label("claude-sonnet-5-6") == "Claude Sonnet 5.6"
    assert model_label("claude-sonnet-5") == "Claude Sonnet 5"
    assert model_label("claude-opus-5-6") == "claude-opus-5-6"
