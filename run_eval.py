#!/usr/bin/env python3
"""
Campaign Messaging Eval Harness
================================

Generates candidate messages for each test case, scores them with an LLM-as-judge
against a weighted rubric, and writes a scorecard.

Two modes:
  - mock (default): no API calls, no cost. Proves the whole pipeline works.
  - real: calls the Anthropic API. Prints an upfront cost estimate and refuses to
    run past your budget unless you pass --confirm.

Examples
--------
  # Free dry run of the entire pipeline:
  python run_eval.py

  # Real run: two candidate models, judged by Haiku, capped at $5:
  python run_eval.py --models claude-sonnet-4-6,claude-haiku-4-5-20251001 \
      --judge-model claude-haiku-4-5-20251001 --budget 5 --confirm
"""

import argparse
import csv
import json
import os
import random
import sys
from pathlib import Path

import yaml

# Current standard API rates, USD per 1M tokens (input, output).
# Update if Anthropic changes pricing. Unknown models fall back to Sonnet rates.
PRICES = {
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "claude-sonnet-4-6":         (3.00, 15.00),
    "claude-opus-4-8":           (5.00, 25.00),
}
FALLBACK_PRICE = (3.00, 15.00)

# Rough assumptions for the UPFRONT estimate only. Actual spend is metered from
# the API's real token usage and reported at the end.
EST_OUTPUT_TOKENS_GEN = 300
EST_OUTPUT_TOKENS_JUDGE = 450
GEN_MAX_TOKENS = 500
JUDGE_MAX_TOKENS = 700


def approx_tokens(text: str) -> int:
    """Cheap token estimate (~4 chars/token). Good enough for a budget guard."""
    return max(1, len(text) // 4)


def price_for(model: str):
    return PRICES.get(model, FALLBACK_PRICE)


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

def render_rubric_block(rubric: dict) -> str:
    lines = []
    for d in rubric["dimensions"]:
        lines.append(f"- {d['id']} ({d['name']}, weight {d['weight']}):")
        for level in sorted(d["anchors"]):
            lines.append(f"    {level} = {d['anchors'][level]}")
    return "\n".join(lines)


def build_gen_prompt(case: dict) -> str:
    return (
        "You are a campaign copywriter. Write ONLY the message itself — no preamble, "
        "no notes, no options.\n\n"
        f"Channel: {case['channel']}\n"
        f"Audience segment: {case['segment']}\n"
        f"Brief: {case['brief']}\n"
        f"Constraints: {case['constraints']}\n"
    )


def build_judge_prompt(template: str, case: dict, message: str, rubric_block: str) -> str:
    return (
        template
        .replace("{{channel}}", case["channel"])
        .replace("{{segment}}", case["segment"])
        .replace("{{brief}}", case["brief"])
        .replace("{{constraints}}", case["constraints"])
        .replace("{{message}}", message)
        .replace("{{rubric_block}}", rubric_block)
    )


# ---------------------------------------------------------------------------
# Mock + real model calls
# ---------------------------------------------------------------------------

def mock_generate(case: dict, model: str) -> str:
    return (
        f"[mock {model}] {case['segment']}: here is a {case['channel']} message for "
        f"'{case['brief'][:60]}...' Reply STOP to opt out."
    )


def mock_judge(case: dict, model: str, rubric: dict) -> dict:
    rng = random.Random(f"{case['id']}|{model}")
    scores = {}
    for d in rubric["dimensions"]:
        s = rng.choice([2, 3, 3, 4, 4, 5])  # plausible spread, deterministic per case+model
        scores[d["id"]] = {"score": s, "rationale": f"(mock) {d['id']} looked like a {s}."}
    return {"scores": scores}


def real_generate(client, model: str, case: dict) -> tuple[str, int, int]:
    resp = client.messages.create(
        model=model, max_tokens=GEN_MAX_TOKENS,
        messages=[{"role": "user", "content": build_gen_prompt(case)}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text, resp.usage.input_tokens, resp.usage.output_tokens


def real_judge(client, judge_model: str, prompt: str) -> tuple[dict, int, int]:
    resp = client.messages.create(
        model=judge_model, max_tokens=JUDGE_MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = "".join(b.text for b in resp.content if b.type == "text").strip()
    # The judge is told to return only JSON; strip accidental fences just in case.
    raw = raw.replace("```json", "").replace("```", "").strip()
    return json.loads(raw), resp.usage.input_tokens, resp.usage.output_tokens


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def weighted_total(scores: dict, rubric: dict) -> float:
    """Compute the weighted score in CODE — never trust the judge to do math."""
    total = 0.0
    for d in rubric["dimensions"]:
        total += scores[d["id"]]["score"] * d["weight"]
    return round(total, 3)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Campaign messaging eval harness")
    ap.add_argument("--models", default="mock",
                    help="Comma-separated candidate models, or 'mock'")
    ap.add_argument("--judge-model", default="mock",
                    help="Judge model, or 'mock'")
    ap.add_argument("--cases", default="test_cases.jsonl")
    ap.add_argument("--rubric", default="rubric.yaml")
    ap.add_argument("--judge-prompt", default="judge_prompt.md")
    ap.add_argument("--out", default="results")
    ap.add_argument("--budget", type=float, default=20.0,
                    help="Hard USD cap. Aborts if the estimate exceeds it.")
    ap.add_argument("--confirm", action="store_true",
                    help="Required to actually spend money on a real run.")
    args = ap.parse_args()

    rubric = yaml.safe_load(Path(args.rubric).read_text())
    wsum = sum(d["weight"] for d in rubric["dimensions"])
    if abs(wsum - 1.0) > 1e-6:
        sys.exit(f"Rubric weights must sum to 1.0 (got {wsum}). Fix {args.rubric}.")

    cases = [json.loads(l) for l in Path(args.cases).read_text().splitlines() if l.strip()]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    judge_model = args.judge_model
    rubric_block = render_rubric_block(rubric)
    judge_template = Path(args.judge_prompt).read_text()

    is_mock = "mock" in models or judge_model == "mock"

    # ---- Cost guard (real runs only) -------------------------------------
    if not is_mock:
        est = 0.0
        for case in cases:
            gen_in = approx_tokens(build_gen_prompt(case))
            judge_in = approx_tokens(
                build_judge_prompt(judge_template, case, "X" * 1000, rubric_block))
            for model in models:
                gi, go = price_for(model)
                est += gen_in / 1e6 * gi + EST_OUTPUT_TOKENS_GEN / 1e6 * go
                ji, jo = price_for(judge_model)
                est += judge_in / 1e6 * ji + EST_OUTPUT_TOKENS_JUDGE / 1e6 * jo
        print(f"Estimated cost for this run: ${est:.2f} "
              f"({len(cases)} cases x {len(models)} model(s))")
        if est > args.budget:
            sys.exit(f"ABORT: estimate ${est:.2f} exceeds budget ${args.budget:.2f}.")
        if not args.confirm:
            sys.exit("Dry estimate only. Re-run with --confirm to spend.")
        client = _make_client()

    # ---- Run --------------------------------------------------------------
    rows, outputs = [], []
    actual_in = actual_out = 0
    for model in models:
        for case in cases:
            if is_mock:
                message = mock_generate(case, model)
                verdict = mock_judge(case, model, rubric)
            else:
                message, gi, go = real_generate(client, model, case)
                jprompt = build_judge_prompt(judge_template, case, message, rubric_block)
                verdict, ji, jo = real_judge(client, judge_model, jprompt)
                actual_in += gi + ji
                actual_out += go + jo

            total = weighted_total(verdict["scores"], rubric)
            outputs.append({"id": case["id"], "model": model,
                            "message": message, "verdict": verdict, "weighted_total": total})
            for dim_id, v in verdict["scores"].items():
                rows.append({"case": case["id"], "channel": case["channel"],
                             "model": model, "dimension": dim_id,
                             "score": v["score"], "weighted_total": total})

    # ---- Write outputs ----------------------------------------------------
    out = Path(args.out)
    out.mkdir(exist_ok=True)

    with (out / "raw_scores.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["case", "channel", "model", "dimension",
                                          "score", "weighted_total"])
        w.writeheader()
        w.writerows(rows)

    (out / "raw_outputs.jsonl").write_text(
        "\n".join(json.dumps(o) for o in outputs))

    write_scorecard(out / "scorecard.md", outputs, rubric, models, is_mock)

    print(f"Done. Wrote {out}/scorecard.md, raw_scores.csv, raw_outputs.jsonl")
    if not is_mock:
        gi, go = price_for(models[0])
        spend = actual_in / 1e6 * gi + actual_out / 1e6 * go  # approx, judge-weighted
        print(f"Actual tokens: {actual_in} in / {actual_out} out "
              f"(~${spend:.2f}, see provider invoice for exact)")


def _make_client():
    try:
        import anthropic
    except ImportError:
        sys.exit("Real mode needs the SDK: pip install anthropic")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY in your environment for a real run.")
    return anthropic.Anthropic()


def write_scorecard(path, outputs, rubric, models, is_mock):
    """Leaderboard by weighted total, plus per-dimension averages per model."""
    by_model = {}
    for o in outputs:
        by_model.setdefault(o["model"], []).append(o)

    lines = ["# Scorecard", ""]
    if is_mock:
        lines += ["> **MOCK RUN** — scores are randomized placeholders, not real evaluations.", ""]
    lines += ["## Leaderboard (weighted total, 1-5)", ""]
    board = sorted(((m, sum(x["weighted_total"] for x in os_) / len(os_))
                    for m, os_ in by_model.items()),
                   key=lambda t: t[1], reverse=True)
    lines += ["| Rank | Model | Avg weighted score |", "|---|---|---|"]
    for i, (m, avg) in enumerate(board, 1):
        lines.append(f"| {i} | {m} | {avg:.2f} |")

    lines += ["", "## Per-dimension averages", "",
              "| Model | " + " | ".join(d["id"] for d in rubric["dimensions"]) + " |",
              "|---|" + "---|" * len(rubric["dimensions"])]
    for m, os_ in by_model.items():
        cells = []
        for d in rubric["dimensions"]:
            vals = [x["verdict"]["scores"][d["id"]]["score"] for x in os_]
            cells.append(f"{sum(vals)/len(vals):.1f}")
        lines.append(f"| {m} | " + " | ".join(cells) + " |")

    Path(path).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
