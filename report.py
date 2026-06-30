#!/usr/bin/env python3
"""
Dashboard generator for the campaign messaging eval harness.

Reads results/raw_outputs.jsonl + rubric.yaml and writes a single self-contained
results/dashboard.html (no server, no external dependencies) that opens in any
browser. Re-run it any time after run_eval.py to refresh the report.

    python report.py
"""

import html
import json
from pathlib import Path

import yaml

# ---- friendly display names (fall back to prettified ids) -------------------
MODEL_NAMES = {
    "claude-haiku-4-5-20251001": "Haiku 4.5",
    "claude-opus-4-8": "Opus 4.8",
    "claude-sonnet-4-6": "Sonnet 4.6",
}
CASE_TITLES = {
    "phone_persuasion_coastal_gop_01": "Coastal Republicans",
    "phone_persuasion_eminent_domain_01": "Eminent-domain homeowners",
    "phone_persuasion_dem_base_id_01": "Base Democrats \u00b7 nonpartisan ballot",
    "phone_persuasion_npp_bio_01": "No Party Preference",
}
MODEL_COLORS = ["#2D4A7C", "#9B4D6E", "#3E7D5A"]  # series colors, in rank order
SCORE_STOPS = {1: "#B23A2E", 2: "#CF7A33", 3: "#D9A441", 4: "#7FA86B", 5: "#3E7D5A"}


def pretty_model(m):
    return MODEL_NAMES.get(m, m)


def pretty_case(c):
    return CASE_TITLES.get(c, c.replace("_", " ").title())


def score_color(s):
    return SCORE_STOPS.get(int(round(s)), "#888")


def load():
    rubric = yaml.safe_load(Path("rubric.yaml").read_text())
    dims = [(d["id"], d["name"], d["weight"]) for d in rubric["dimensions"]]
    rows = [json.loads(l) for l in
            Path("results/raw_outputs.jsonl").read_text().splitlines() if l.strip()]
    return dims, rows


def x_for(score, left=160, right=690):
    return left + (score - 1) / 4 * (right - left)


def dumbbell_svg(dims, model_avgs, models):
    """Per-dimension connected-dot chart showing where the two models diverge."""
    ma, mb = models[0], models[1]
    ca, cb = MODEL_COLORS[0], MODEL_COLORS[1]
    order = sorted(dims, key=lambda d: -abs(model_avgs[ma][d[0]] - model_avgs[mb][d[0]]))
    rh, top, width = 40, 44, 760
    height = top + len(order) * rh + 16
    p = [f'<svg viewBox="0 0 {width} {height}" role="img" '
         f'aria-label="Per-dimension score comparison" class="dumbbell">']
    # axis ticks
    for s in range(1, 6):
        xx = x_for(s)
        p.append(f'<line x1="{xx:.0f}" y1="{top-12}" x2="{xx:.0f}" y2="{top+len(order)*rh-8}" '
                 f'class="grid"/>')
        p.append(f'<text x="{xx:.0f}" y="{top-18}" class="tick">{s}</text>')
    for i, (did, name, _) in enumerate(order):
        y = top + i * rh + rh / 2
        av, bv = model_avgs[ma][did], model_avgs[mb][did]
        xa, xb = x_for(av), x_for(bv)
        p.append(f'<text x="148" y="{y+4:.0f}" class="dim-label">{html.escape(name.split(" (")[0])}</text>')
        p.append(f'<line x1="{min(xa,xb):.0f}" y1="{y:.0f}" x2="{max(xa,xb):.0f}" y2="{y:.0f}" class="bar"/>')
        p.append(f'<circle cx="{xa:.0f}" cy="{y:.0f}" r="6" fill="{ca}"/>')
        p.append(f'<circle cx="{xb:.0f}" cy="{y:.0f}" r="6" fill="{cb}"/>')
        gap = bv - av
        if abs(gap) >= 0.2:
            leader, col = (ma, ca) if av > bv else (mb, cb)
            tag = "discipline" if av > bv and did in ("compliance_safety", "factual_grounding") else \
                  ("fluency" if bv > av and did == "persuasiveness" else "")
            label = f"{pretty_model(leader)} +{abs(gap):.2f}"
            if tag:
                label += f"  \u00b7 {tag}"
            p.append(f'<text x="708" y="{y+4:.0f}" class="gap" fill="{col}">{label}</text>')
        else:
            p.append(f'<text x="708" y="{y+4:.0f}" class="gap muted">tied</text>')
    p.append("</svg>")
    return "\n".join(p)


def grid_html(dims, rows, models, cases):
    head = "".join(f"<th>{html.escape(n.split(' (')[0])}</th>" for _, n, _ in dims)
    body = []
    for cid in cases:
        for mi, m in enumerate(models):
            e = next((r for r in rows if r["id"] == cid and r["model"] == m), None)
            if not e:
                continue
            cells = []
            for did, _, _ in dims:
                s = e["verdict"]["scores"][did]["score"]
                flag = "" if s == 5 else " flag"
                cells.append(f'<td class="cell{flag}" style="background:{score_color(s)}">{s}</td>')
            first = (f'<td class="case" rowspan="{len(models)}">{html.escape(pretty_case(cid))}</td>'
                     if mi == 0 else "")
            body.append(
                f'<tr>{first}<td class="model"><span class="dot" style="background:{MODEL_COLORS[mi]}"></span>'
                f'{html.escape(pretty_model(m))}</td>{"".join(cells)}'
                f'<td class="total">{e["weighted_total"]:.2f}</td></tr>')
    return (f'<table class="grid"><thead><tr><th>Segment</th><th>Model</th>{head}'
            f'<th>Total</th></tr></thead><tbody>{"".join(body)}</tbody></table>')


def cards_html(dims, rows, models, cases):
    out = []
    for cid in cases:
        cols = []
        has_flag = False
        for mi, m in enumerate(models):
            e = next((r for r in rows if r["id"] == cid and r["model"] == m), None)
            if not e:
                continue
            chips, notes = [], []
            for did, name, _ in dims:
                sc = e["verdict"]["scores"][did]
                chips.append(f'<span class="chip" style="background:{score_color(sc["score"])}">'
                             f'{name.split(" (")[0]} {sc["score"]}</span>')
                if sc["score"] < 5:
                    has_flag = True
                    notes.append(f'<li><b>{html.escape(name.split(" (")[0])} ({sc["score"]}):</b> '
                                 f'{html.escape(sc["rationale"])}</li>')
            note_html = f'<ul class="notes">{"".join(notes)}</ul>' if notes else \
                '<p class="clean">All dimensions scored 5.</p>'
            cols.append(
                f'<div class="col"><div class="col-head"><span class="dot" '
                f'style="background:{MODEL_COLORS[mi]}"></span>{html.escape(pretty_model(m))}'
                f'<span class="col-total">{e["weighted_total"]:.2f}</span></div>'
                f'<blockquote>{html.escape(e["message"])}</blockquote>'
                f'<div class="chips">{"".join(chips)}</div>{note_html}</div>')
        badge = '<span class="badge">deductions inside</span>' if has_flag else ""
        out.append(
            f'<details{" open" if has_flag else ""}><summary>{html.escape(pretty_case(cid))}'
            f'{badge}</summary><div class="cols">{"".join(cols)}</div></details>')
    return "\n".join(out)


def main():
    dims, rows = load()
    models = sorted({r["model"] for r in rows},
                    key=lambda m: -sum(r["weighted_total"] for r in rows if r["model"] == m))
    cases = list(dict.fromkeys(r["id"] for r in rows))
    n_cases = len(cases)

    model_avgs, leaderboard = {}, []
    for m in models:
        mrows = [r for r in rows if r["model"] == m]
        model_avgs[m] = {did: sum(r["verdict"]["scores"][did]["score"] for r in mrows) / len(mrows)
                         for did, _, _ in dims}
        leaderboard.append((m, sum(r["weighted_total"] for r in mrows) / len(mrows)))
    leaderboard.sort(key=lambda t: -t[1])
    top_gap = abs(leaderboard[0][1] - leaderboard[1][1]) if len(leaderboard) > 1 else 0

    lb_html = ""
    for i, (m, avg) in enumerate(leaderboard):
        pct = (avg / 5) * 100
        lb_html += (f'<div class="lb-row"><span class="lb-name">{html.escape(pretty_model(m))}</span>'
                    f'<span class="lb-track"><span class="lb-fill" style="width:{pct:.1f}%;'
                    f'background:{MODEL_COLORS[i]}"></span></span>'
                    f'<span class="lb-val">{avg:.2f}</span></div>')

    dumbbell = dumbbell_svg(dims, model_avgs, models)
    grid = grid_html(dims, rows, models, cases)
    cards = cards_html(dims, rows, models, cases)
    judge_note = ("Sonnet 4.6 as judge \u00b7 " if any(r["model"] == "claude-sonnet-4-6"
                  for r in rows) else "")

    page = TEMPLATE
    for k, v in {
        "{{lead_model}}": pretty_model(leaderboard[0][0]),
        "{{n}}": str(n_cases),
        "{{models}}": " vs ".join(pretty_model(m) for m in models),
        "{{topgap}}": f"{top_gap:.2f}",
        "{{leaderboard}}": lb_html,
        "{{dumbbell}}": dumbbell,
        "{{grid}}": grid,
        "{{cards}}": cards,
    }.items():
        page = page.replace(k, v)

    out = Path("results/dashboard.html")
    out.write_text(page)
    print(f"Wrote {out}  \u2014 open it in a browser.")


TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Campaign Messaging Eval \u2014 Field Report</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&display=swap" rel="stylesheet">
<style>
:root{
  --ink:#15171C; --paper:#F3F1EB; --card:#FFFFFF; --rule:#E0DDD2;
  --muted:#6B6E76; --accent:#2D4A7C;
  --serif:'Fraunces',Georgia,'Times New Roman',serif;
  --sans:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
  --mono:ui-monospace,'SF Mono',Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);
  line-height:1.55;-webkit-font-smoothing:antialiased}
.wrap{max-width:920px;margin:0 auto;padding:48px 24px 96px}
.eyebrow{font-family:var(--mono);font-size:12px;letter-spacing:.14em;text-transform:uppercase;
  color:var(--accent);margin:0 0 14px}
h1{font-family:var(--serif);font-weight:600;font-size:clamp(30px,5vw,46px);line-height:1.08;
  letter-spacing:-.01em;margin:0 0 16px;max-width:18ch}
.lede{font-size:18px;color:#2c2f36;max-width:60ch;margin:0 0 8px}
.meta{font-family:var(--mono);font-size:12.5px;color:var(--muted);margin-top:18px}
section{margin-top:56px}
.kicker{font-family:var(--mono);font-size:12px;letter-spacing:.12em;text-transform:uppercase;
  color:var(--muted);margin:0 0 6px}
h2{font-family:var(--serif);font-weight:600;font-size:24px;margin:0 0 18px;letter-spacing:-.01em}
.note{font-size:14.5px;color:var(--muted);max-width:64ch}
/* leaderboard */
.lb-row{display:grid;grid-template-columns:120px 1fr 56px;align-items:center;gap:14px;margin:10px 0}
.lb-name{font-weight:600}
.lb-track{height:14px;background:#E7E4DA;border-radius:7px;overflow:hidden}
.lb-fill{display:block;height:100%;border-radius:7px}
.lb-val{font-family:var(--mono);text-align:right;font-size:15px}
.tie{display:inline-block;margin-top:10px;font-size:13.5px;color:var(--ink);
  background:#EDEAE0;border:1px solid var(--rule);border-radius:999px;padding:4px 12px}
/* dumbbell */
.dumbbell{width:100%;height:auto;margin-top:8px}
.dumbbell .grid{stroke:#E0DDD2;stroke-width:1}
.dumbbell .tick{fill:var(--muted);font-family:var(--mono);font-size:11px;text-anchor:middle}
.dumbbell .dim-label{fill:var(--ink);font-family:var(--sans);font-size:13px;text-anchor:end}
.dumbbell .bar{stroke:#C9C5B8;stroke-width:3}
.dumbbell .gap{font-family:var(--mono);font-size:12px}
.dumbbell .gap.muted{fill:#A7A398}
.legend{display:flex;gap:18px;font-size:13px;color:var(--muted);margin:6px 0 0}
.legend .dot{margin-right:6px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;vertical-align:middle}
/* grid */
.grid-wrap{overflow-x:auto;border:1px solid var(--rule);border-radius:10px;background:var(--card)}
table.grid{border-collapse:collapse;width:100%;font-size:13px;min-width:640px}
table.grid th{font-family:var(--mono);font-weight:500;font-size:11px;letter-spacing:.04em;
  text-transform:uppercase;color:var(--muted);padding:12px 8px;text-align:center;
  border-bottom:1px solid var(--rule);white-space:nowrap}
table.grid th:first-child,table.grid th:nth-child(2){text-align:left}
.case{font-weight:600;font-size:13.5px;vertical-align:middle;padding:10px 12px;
  border-bottom:1px solid var(--rule);background:#FBFAF6}
.model{padding:8px 12px;white-space:nowrap;border-bottom:1px solid #F0EEE6;color:#33363d}
.model .dot{margin-right:7px}
.cell{font-family:var(--mono);color:#fff;text-align:center;font-size:13px;width:54px;
  border-bottom:1px solid #F0EEE6}
.cell.flag{outline:2px solid var(--ink);outline-offset:-3px;font-weight:700}
.total{font-family:var(--mono);text-align:center;font-weight:700;border-bottom:1px solid #F0EEE6;
  background:#FBFAF6}
/* cards */
details{border:1px solid var(--rule);border-radius:10px;background:var(--card);margin:12px 0;
  overflow:hidden}
summary{cursor:pointer;padding:16px 18px;font-weight:600;font-size:16px;list-style:none;
  display:flex;align-items:center;gap:12px}
summary::-webkit-details-marker{display:none}
summary::before{content:"+";font-family:var(--mono);color:var(--accent);font-size:18px}
details[open] summary::before{content:"–"}
.badge{font-family:var(--mono);font-size:10.5px;text-transform:uppercase;letter-spacing:.06em;
  color:#8A3A2E;background:#F4E3DD;border:1px solid #E4C5BC;border-radius:999px;padding:3px 9px;
  margin-left:auto}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:1px;background:var(--rule);
  border-top:1px solid var(--rule)}
.col{background:var(--card);padding:18px}
.col-head{display:flex;align-items:center;gap:8px;font-weight:600;margin-bottom:10px}
.col-total{margin-left:auto;font-family:var(--mono);font-size:13px;color:var(--muted)}
blockquote{margin:0 0 14px;padding:12px 14px;background:#FAF8F2;border-left:3px solid var(--accent);
  border-radius:0 6px 6px 0;font-size:14px;line-height:1.55;white-space:pre-wrap}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.chip{font-family:var(--mono);font-size:11px;color:#fff;padding:3px 8px;border-radius:5px}
.notes{margin:0;padding-left:18px;font-size:13px;color:#3a3d44}
.notes li{margin:5px 0}
.clean{font-size:13px;color:#3E7D5A;margin:0}
/* limitations */
.limits{background:#EDEAE0;border:1px solid var(--rule);border-radius:10px;padding:20px 24px}
.limits ul{margin:8px 0 0;padding-left:18px;font-size:14px;color:#33363d}
.limits li{margin:6px 0}
footer{margin-top:56px;font-family:var(--mono);font-size:12px;color:var(--muted);
  border-top:1px solid var(--rule);padding-top:18px}
@media(max-width:680px){.cols{grid-template-columns:1fr}.lb-row{grid-template-columns:90px 1fr 48px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
</style></head>
<body><div class="wrap">

<header>
  <p class="eyebrow">Campaign Messaging Eval \u2014 Field Report</p>
  <h1>The flagship writes the better script \u2014 and breaks the rules doing it.</h1>
  <p class="lede">A weighted, anchored rubric scored AI-generated phone-persuasion scripts
  across four voter segments. The pricier model wrote richer copy, yet a cheaper model
  matched it overall by staying disciplined on disclosure and factual grounding.</p>
  <p class="meta">{{models}} \u00b7 judged by Sonnet 4.6 \u00b7 {{n}} segments \u00b7 single run \u00b7 LLM-as-judge</p>
</header>

<section>
  <p class="kicker">Leaderboard</p>
  <h2>Average weighted score</h2>
  {{leaderboard}}
  <span class="tie">Gap of {{topgap}} at n={{n}} \u2014 read as a tie, not a winner.</span>
</section>

<section>
  <p class="kicker">The finding</p>
  <h2>Where the two models diverge</h2>
  <p class="note">Three dimensions are pinned at 5.0 for both models. The signal lives in
  the three that move: the flagship edges ahead on persuasiveness (fluency), and falls
  behind on compliance and factual grounding (discipline).</p>
  {{dumbbell}}
  <div class="legend">
    <span><span class="dot" style="background:#2D4A7C"></span>Haiku 4.5</span>
    <span><span class="dot" style="background:#9B4D6E"></span>Opus 4.8</span>
  </div>
</section>

<section>
  <p class="kicker">Evidence grid</p>
  <h2>Every score, every script</h2>
  <p class="note">A field of 5s with a few cells flagged: the ceiling effect is real, and the
  divergence comes down to three specific deductions \u2014 outlined below.</p>
  <div class="grid-wrap">{{grid}}</div>
</section>

<section>
  <p class="kicker">Drill down</p>
  <h2>The scripts and the judge's reasons</h2>
  <p class="note">Cards with deductions are open by default \u2014 that is where the story is.</p>
  {{cards}}
</section>

<section>
  <p class="kicker">Read with care</p>
  <div class="limits">
    <strong>Limitations.</strong>
    <ul>
      <li>n={{n}}: each deduction is a single script \u2014 a hypothesis to test at scale, not a proven pattern.</li>
      <li>One run, one judge: no variance estimate, and the judge scored generously.</li>
      <li>Ceiling effect: five of six dimensions near-maxed; the rubric needs harder anchors to resolve more.</li>
      <li>One candidate, one channel (live persuasion calls) \u2014 results don't generalize beyond it.</li>
    </ul>
  </div>
</section>

<footer>Generated by report.py from results/raw_outputs.jsonl \u2014 re-run after any eval to refresh.</footer>

</div></body></html>"""


if __name__ == "__main__":
    main()
