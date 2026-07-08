"""
explain/render.py — Explanation → Markdown / HTML.

Renders the stable schema into human-readable form. It reads ONLY the contract,
so the same renderer works for every model's explanations — past, present and
future — and a stored explanation renders identically long after its model is
gone.
"""

from __future__ import annotations

import html
from typing import Any

from explain.reasoning_graph import graph_to_text
from explain.schema import Explanation


def _num(x, nd=3):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def to_markdown(e: Explanation) -> str:
    L = [f"# Why: {e.recommendation_label or e.recommendation}", "",
         e.summary, "",
         f"*Model: {e.model_name} v{e.model_version} · schema {e.schema_version}*", "",
         "## Confidence & Uncertainty",
         f"- Confidence: **{e.confidence.score:.0%}** "
         f"({e.confidence.method}{', calibrated' if e.confidence.calibrated else ''})",
         f"- Outcome interval: [{_num(e.uncertainty.interval[0])}, "
         f"{_num(e.uncertainty.interval[1])}]"
         + (f" (σ={_num(e.uncertainty.sigma)})" if e.uncertainty.sigma else ""), ""]

    ex = e.expected
    L += ["## Expected outcome",
          f"- Expected yield: **{_num(ex.yield_frac)}**"
          + (f" · gain {ex.currency} {_num(ex.gain,0)}" if ex.gain is not None else "")
          + (f" · cost {ex.currency} {_num(ex.cost,0)}" if ex.cost is not None else "")
          + (f" · net {ex.currency} {_num(ex.net,0)}" if ex.net is not None else ""), ""]

    L += ["## Risk",
          f"- Level: **{e.risk.level}**"
          + (f" (score {_num(e.risk.score)})" if e.risk.score is not None else "")
          + (f" · downside P10 {_num(e.risk.downside_p10)}" if e.risk.downside_p10 is not None else ""),
          *([f"  - {f}" for f in e.risk.factors]), ""]

    if e.evidence:
        L += ["## Evidence"]
        for ev in e.evidence:
            cite = f"  [{', '.join(ev.citation_ids)}]" if ev.citation_ids else ""
            contrib = f" ({ev.contribution:+.3f})" if ev.contribution is not None else ""
            L.append(f"- {ev.statement}{contrib}{cite}")
        L.append("")

    if e.reasoning_graph.nodes:
        L += ["## Reasoning graph", "```", graph_to_text(e.reasoning_graph), "```", ""]

    if e.alternatives:
        L += ["## Alternatives considered",
              "| Action | Exp. yield | Gain | Cost | Risk | Why not |",
              "|---|---|---|---|---|---|"]
        for a in e.alternatives:
            L.append(f"| {a.label or a.action} | {_num(a.expected_yield)} | "
                     f"{_num(a.expected_gain,0)} | {_num(a.expected_cost,0)} | "
                     f"{a.risk or '—'} | {a.why_not} |")
        L.append("")

    if e.citations:
        L += ["## Citations"]
        for c in e.citations:
            u = f" — {c.url}" if c.url else ""
            L.append(f"- `{c.id}` {c.title} ({c.source}){u}")
        L.append("")

    if e.trace:
        L += ["## Decision trace"]
        for t in e.trace:
            L.append(f"{t.step}. **{t.component}** — {t.summary}")
        L.append("")
    return "\n".join(L)


def to_html(e: Explanation) -> str:
    body = html.escape(to_markdown(e))
    return (f"<!doctype html><meta charset='utf-8'><title>Explanation</title>"
            f"<style>body{{font:14px/1.6 system-ui,sans-serif;max-width:820px;"
            f"margin:2rem auto;padding:0 1rem;color:#1f2328}}"
            f"pre{{background:#f6f8fa;padding:12px;border-radius:8px;white-space:pre-wrap}}"
            f"</style><article><pre>{body}</pre></article>")
