# Campaign Messaging Eval Harness

An evaluation harness that makes the quality of AI-generated campaign messaging
**measurable instead of subjective**. It generates copy for realistic campaign
scenarios, scores each output with an LLM-as-judge against a weighted rubric, and
produces a model-by-model scorecard.

The thesis: as generative AI floods political communication, the bottleneck isn't
producing messages — it's telling good ones from slop at scale. This is a small,
honest measurement layer for exactly that problem.

## What's here

| File | Purpose |
|---|---|
| `rubric.yaml` | The 6-dimension weighted quality rubric with anchored 1–5 descriptions |
| `test_cases.jsonl` | Realistic campaign scenarios across channels and voter segments |
| `judge_prompt.md` | The LLM-as-judge prompt template |
| `run_eval.py` | The harness: generate → judge → aggregate → scorecard |
| `results/` | Generated scorecard, raw scores (CSV), and raw outputs (JSONL) |

## How it works

1. For each test case, a **candidate model** writes the message to the brief.
2. A **judge model** scores that message on each rubric dimension (1–5) and gives a
   one-sentence rationale, returning structured JSON.
3. The **weighted total is computed in code**, never by the judge — LLMs are
   unreliable at arithmetic, and keeping math out of the model keeps scores auditable.
4. Results roll up into a leaderboard and per-dimension averages.

## Quick start

```bash
pip install -r requirements.txt

# Free: runs the entire pipeline with mock generation + judging, no API calls.
python run_eval.py

# Real run, capped at $5, judged by Haiku (cheapest):
export ANTHROPIC_API_KEY=sk-...
python run_eval.py \
  --models claude-sonnet-4-6,claude-haiku-4-5-20251001 \
  --judge-model claude-haiku-4-5-20251001 \
  --budget 5 --confirm
```

## Cost

Calls are tiny (a text or short email + a JSON verdict), so a full benchmark is
cheap. A 30-case × 3-model run judged by Haiku 4.5 runs roughly **$0.50–0.60**.
Two safeguards keep you in control:

- **Mock-first default** — all development and debugging costs nothing.
- **Budget guard** — real runs print an upfront estimate and refuse to proceed if it
  exceeds `--budget`, and won't spend at all without `--confirm`.

## Extending it

- **Add test cases**: append JSONL lines to `test_cases.jsonl`. The strongest cases
  come from real campaign experience — segments and constraints that actually bite.
  This pilot holds channel and call type constant (live persuasion calls) and varies
  the voter segment, which isolates segment fit; aim for 20–30 segments, then branch
  into other call jobs (voter ID, GOTV, recruitment).
- **Tune the rubric**: edit weights and anchors in `rubric.yaml` to match the values
  of the org you're evaluating for. Weights must sum to 1.0.
- **Add candidate models**: pass any Anthropic model id in `--models`. To benchmark a
  non-Anthropic model, generate its outputs separately and add a loader.

## Findings (pilot run)

**Setup.** Four live-call persuasion scripts for a single San Diego City Council
candidate, each written to a different voter segment (crossover Republicans,
homeowners facing eminent domain, base Democrats on a nonpartisan ballot, and No
Party Preference voters). Two candidate models — Claude Haiku 4.5 and Claude Opus 4.8
— each wrote all four; a third model, Claude Sonnet 4.6, served as judge. Sonnet was
chosen as judge specifically because it was *not* one of the candidates, so no model
graded its own work. Single run.

**Headline: the flagship did not earn its price.** Haiku averaged 4.65 on the weighted
1–5 scale; Opus, at roughly five times the per-token cost, averaged 4.59. At this
sample size that is a tie, not a win — but the more useful read is that the expensive
model showed no quality advantage on this task, and if anything the cheaper model was
marginally more disciplined.

**Where they diverged: a fluency-versus-discipline tradeoff.** The averages hide the
real story, which lives in two specific scripts. Opus edged Haiku on persuasiveness
(4.0 vs 3.8), driven almost entirely by the crossover-Republican script, where it
chained concrete value propositions while Haiku leaned on generic economic language.
But both of Opus's only point deductions came from that same fluency:

- On the No Party Preference script, Opus opened with a smoother, more conversational
  hook ("Hi, do you have a quick moment?") and in doing so **dropped the required "on
  behalf of" disclosure** — costing it on compliance (3 vs Haiku's 5). Haiku's openings
  are formulaic and identical across all four scripts, which reads as less distinctive
  but guarantees the disclosure every time.
- On the crossover-Republican script, Opus promised "high-paying jobs," a mild
  superlative the brief never supplied — a small **grounding** slip (4 vs 5) the more
  literal Haiku avoided.

So the flagship's strength and its weakness are the same trait: it writes more
naturally and more persuasively, and that same reach is what drifts it off-brief.

**What the eval could and couldn't resolve.** Five of the six rubric dimensions sat at
or near the ceiling, so the instrument's real resolving power came from persuasiveness
plus those two single-case slips. The judge scored consistently but generously. That is
a signal the rubric needs hardening — tougher cases, stricter anchors, or a more
demanding judge — before it can separate models with confidence.

**So what.** For compliance-sensitive, high-volume short-form political copy, the
cheaper model's templated discipline is an asset, not a limitation; the flagship's
fluency is a double-edged sword that would need guardrails (a hard disclosure check, an
explicit grounding constraint) to deploy safely. Match the model to the job: the
flagship where persuasive nuance matters and a human reviews every send, the cheaper
model where compliance and volume dominate.

## Limitations

- **n = 4.** Each divergence above rests on a single script, so these are hypotheses to
  test at larger n, not established patterns. The 0.06 gap on the weighted total is
  noise.
- **One run, one judge.** No variance estimate; the ordering should be confirmed across
  multiple runs. LLM-as-judge also inherits the judge's biases and, here, its leniency.
- **Narrow scope.** One candidate, one channel (live persuasion calls). Results say
  nothing about texts, email, GOTV, or other races.
- **The rubric encodes one set of values** — it is a defensible starting point, not a
  standard.

**Next steps:** expand to 20–30 scripts across more segments, run each configuration
3–5 times for a variance estimate, harden the rubric to break the ceiling effect, and
add a second judge to measure inter-judge agreement.

## License

MIT — see `LICENSE`.

## License

MIT — see `LICENSE`.
