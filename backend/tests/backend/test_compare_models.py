"""scripts/compare_models.py, without spending anything."""

import sys
from pathlib import Path

import pytest
from gjdutils.llm_utils import generate_gpt_from_template  # before conftest fakes it

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import compare_models  # noqa: E402

from config import CLAUDE_MODEL_NAME  # noqa: E402

ENDED = {"stop_reason": "end_turn"}


def test_every_prompt_template_has_an_input():
    templates = {p.stem for p in compare_models.TEMPLATES_DIR.glob("*.jinja")}
    assert set(compare_models.INPUTS) == templates


def test_current_model_has_a_price():
    assert CLAUDE_MODEL_NAME in compare_models.PRICES


def test_sends_nothing_without_the_flag(monkeypatch, capsys):
    monkeypatch.setattr(
        compare_models, "run_one", lambda *a: pytest.fail("made a paid call")
    )
    compare_models.main(["claude-sonnet-5", "claude-sonnet-5-6"])
    printed = capsys.readouterr().out
    assert "22 calls, expected cost about $0.25" in printed
    assert "Nothing sent" in printed


@pytest.mark.parametrize(
    "arguments",
    [
        ["claude-sonnet-5-6", "claude-sonnet-99"],
        ["claude-sonnet-5", "claude-sonnet-5-6", "--sp"],
        ["claude-sonnet-5", "claude-sonnet-5-6", "--runs", "0"],
    ],
    ids=["unknown price", "shortened --spend", "no runs"],
)
def test_bad_arguments_are_refused(arguments, monkeypatch):
    monkeypatch.setattr(
        compare_models, "run_one", lambda *a: pytest.fail("made a paid call")
    )
    with pytest.raises(SystemExit) as stopped:
        compare_models.main(arguments)
    assert stopped.value.code == 2


@pytest.mark.parametrize(
    "out, response, wants_json, expected",
    [
        ("Ένα.\n\nΔύο.", ENDED, False, []),
        ({"lemma": "σπίτι"}, ENDED, True, []),
        ("Ένα.\\n\\nΔύο.", ENDED, False, ["literal \\n"]),
        ("**Τίτλος**\n\nΈνα.", ENDED, False, ["Markdown"]),
        ("Ένα.\n# Δύο", ENDED, False, ["Markdown"]),
        ({"error": "x", "raw_response": "{"}, ENDED, True, ["bad JSON"]),
        ("Ένα", {"stop_reason": "max_tokens"}, False, ["stopped: max_tokens"]),
    ],
)
def test_problems(out, response, wants_json, expected):
    assert compare_models.problems(out, response, wants_json) == expected


def test_failed_call_is_reported_and_saved(monkeypatch, tmp_path):
    class Client:
        @property
        def messages(self):
            raise RuntimeError("no such model")

    monkeypatch.setattr(
        "gjdutils.llm_utils.generate_gpt_from_template", generate_gpt_from_template
    )
    result = compare_models.run_one(Client(), "claude-sonnet-5-6", "generate_topic")
    assert result["problems"] == ["FAILED: RuntimeError: no such model"]

    monkeypatch.setattr(compare_models, "ROOT", tmp_path)
    text = compare_models.summary([result], ["claude-sonnet-5-6"])
    assert "1 of 1 with problems (FAILED calls count as $0)" in text
    folder = compare_models.save([result], text)
    assert "no such model" in (folder / "generate_topic.txt").read_text()


def test_bad_json_is_saved_whole(monkeypatch):
    answer = '{"lemma": ' + "α" * 1000
    response = {
        "stop_reason": "max_tokens",
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "content": [{"type": "thinking"}, {"type": "text", "text": answer}],
    }
    monkeypatch.setattr(
        "gjdutils.llm_utils.generate_gpt_from_template",
        lambda **kwargs: ({"raw_response": answer[:500]}, {"response": response}),
    )
    result = compare_models.run_one(None, "claude-sonnet-5-6", "metadata_for_lemma")
    assert result["problems"] == ["stopped: max_tokens", "bad JSON"]
    assert result["out"] == answer
