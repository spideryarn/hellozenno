#!/usr/bin/env python3
"""Compare two Claude models on every prompt template, before changing CLAUDE_MODEL_NAME.

Prints what it would cost and stops, unless you pass --spend. See docs/reference/AI_MODELS.md.

    python scripts/compare_models.py claude-sonnet-5 claude-sonnet-5-6
    source .env.local && export CLAUDE_API_KEY
    python scripts/compare_models.py claude-sonnet-5 claude-sonnet-5-6 --spend

The inputs are made up: scripts/compare_models_inputs/inputs.json, one entry per template.
"tokens" there is the usual [input, output] size of a call, used to estimate the cost.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = ROOT / "backend" / "prompt_templates"
INPUTS_DIR = Path(__file__).resolve().parent / "compare_models_inputs"
INPUTS = json.loads((INPUTS_DIR / "inputs.json").read_text())

# Dollars per million tokens, (input, output), checked 2026-12-24:
# https://platform.claude.com/docs/en/about-claude/pricing
PRICES = {
    "claude-sonnet-5": (2, 10),
    "claude-sonnet-5-5": (2, 10),
    "claude-sonnet-5-6": (2, 10),
    "claude-opus-5-6": (4, 20),
}


def cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def problems(out: str | dict, response: dict, wants_json: bool) -> list[str]:
    """What a program can notice. Quality still needs a person to read the outputs."""
    found = []
    if response["stop_reason"] != "end_turn":
        found.append(f"stopped: {response['stop_reason']}")
    if wants_json:
        # gjdutils returns this instead of raising when the JSON doesn't parse
        if "raw_response" in out:
            found.append("bad JSON")
    else:
        if "\\n" in out:
            found.append("literal \\n")
        if "**" in out or out.startswith("#") or "\n#" in out:
            found.append("Markdown")
    return found


def run_one(client, model: str, template: str) -> dict:
    from gjdutils.llm_utils import generate_gpt_from_template

    spec = INPUTS[template]
    result = {"template": template, "model": model, "problems": [], "cost": 0.0}
    started = time.time()
    try:
        out, extra = generate_gpt_from_template(
            client=client,
            prompt_template=TEMPLATES_DIR / f"{template}.jinja",
            context_d=spec["context"],
            response_json=spec.get("json", False),
            image_filens=str(INPUTS_DIR / spec["image"]) if "image" in spec else None,
            model=model,
            max_tokens=spec.get("max_tokens"),
        )
        response = extra["response"]
        usage = response["usage"]
        result["out"] = out
        result["cost"] = cost(model, usage["input_tokens"], usage["output_tokens"])
        result["problems"] = problems(out, response, spec.get("json", False))
        if "bad JSON" in result["problems"]:
            # gjdutils keeps only the first 500 characters
            result["out"] = "".join(b.get("text") or "" for b in response["content"])
    except Exception as e:  # one failure is a result, not a reason to stop
        result["problems"] = [f"FAILED: {type(e).__name__}: {e}"]
    result["seconds"] = time.time() - started
    return result


def summary(results: list[dict], models: list[str]) -> str:
    lines = [f"{'template':30}{'model':20}{'seconds':>8}{'cost':>9}  problems"]
    for r in results:
        lines.append(
            f"{r['template']:30}{r['model']:20}{r['seconds']:8.1f}{r['cost']:9.4f}  "
            + "; ".join(r["problems"])
        )
    for model in models:
        mine = [r for r in results if r["model"] == model]
        lines.append(
            f"{'TOTAL':30}{model:20}{sum(r['seconds'] for r in mine):8.1f}"
            f"{sum(r['cost'] for r in mine):9.4f}  "
            f"{sum(bool(r['problems']) for r in mine)} of {len(mine)} with problems"
            + (
                " (FAILED calls count as $0)"
                if any("out" not in r for r in mine)
                else ""
            )
        )
    return "\n".join(lines)


def save(results: list[dict], text: str) -> Path:
    folder = ROOT / "logs" / f"compare_models_{datetime.now():%Y%m%d_%H%M%S}"
    folder.mkdir(parents=True)
    (folder / "summary.txt").write_text(text + "\n")
    for template in dict.fromkeys(r["template"] for r in results):
        parts = []
        for r in results:
            if r["template"] == template:
                out = r.get("out", "; ".join(r["problems"]))
                if not isinstance(out, str):
                    out = json.dumps(out, ensure_ascii=False, indent=2)
                parts.append(f"===== {r['model']}\n{out}\n")
        (folder / f"{template}.txt").write_text("\n".join(parts))
    return folder


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], allow_abbrev=False
    )
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--runs", type=int, default=1, help="calls per template")
    parser.add_argument("--only", nargs="+", choices=INPUTS, metavar="TEMPLATE")
    parser.add_argument("--spend", action="store_true", help="really make the calls")
    args = parser.parse_args(argv)

    if args.runs < 1:
        parser.error("--runs must be at least 1")
    models = [args.old, args.new]
    for model in models:
        if model not in PRICES:
            parser.error(f"add the price of {model} to PRICES in {Path(__file__).name}")

    templates = args.only or list(INPUTS)
    expected = args.runs * sum(
        cost(model, *INPUTS[template]["tokens"])
        for model in models
        for template in templates
    )
    calls = args.runs * len(models) * len(templates)
    print(f"{calls} calls, expected cost about ${expected:.2f}")
    if not args.spend:
        print("Nothing sent. Pass --spend to make the calls.")
        return

    from anthropic import Anthropic
    from gjdutils.env import get_env_var

    client = Anthropic(api_key=get_env_var("CLAUDE_API_KEY"))
    jobs = [(m, t) for t in templates for m in models for _ in range(args.runs)]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda job: run_one(client, *job), jobs))

    text = summary(results, models)
    print(text)
    print(f"Now read the outputs: {save(results, text)}")
    if any(r["problems"] for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
