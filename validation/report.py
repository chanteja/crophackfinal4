"""
validation/report.py — automatic Markdown / HTML reports.

Turns an evaluation/trial results bundle into a shareable scientific report:
headline findings, per-benchmark metric tables, calibration summary, and
field-trial impact with significance. Deterministic and text-based so it can be
committed, diffed, and audited across model versions.
"""

from __future__ import annotations

import time
from typing import Any


def _f(x, nd=4):
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def markdown_report(results: dict[str, Any], *, title: str = "CropDoctor Validation Report") -> str:
    L = [f"# {title}", "",
         f"_Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}_", ""]

    # headline
    L += ["## Summary", ""]
    hs = results.get("headline", {})
    if hs:
        for k, v in hs.items():
            L.append(f"- **{k}**: {_f(v)}")
        L.append("")

    for ev in results.get("evaluations", []):
        L += [f"## Benchmark: `{ev['dataset']}` ({ev['task']}, n={ev['n']})", ""]
        m = ev["metrics"]
        if ev["task"] == "classification":
            L += [f"- Accuracy: **{_f(m.get('accuracy'))}**  ·  "
                  f"Macro-F1: **{_f(m.get('macro',{}).get('f1'))}**  ·  "
                  f"Weighted-F1: {_f(m.get('weighted',{}).get('f1'))}", "",
                  "| Class | Precision | Recall | F1 | Support |",
                  "|---|---|---|---|---|"]
            for cls, pc in m.get("per_class", {}).items():
                L.append(f"| {cls} | {_f(pc['precision'])} | {_f(pc['recall'])} "
                         f"| {_f(pc['f1'])} | {pc['support']} |")
            L.append("")
        elif ev["task"] == "calibration":
            L += [f"- ECE: **{_f(m.get('ece'))}**  ·  MCE: {_f(m.get('mce'))}  ·  "
                  f"Brier: {_f(m.get('brier'))}",
                  f"- Mean confidence {_f(m.get('mean_confidence'))} vs observed "
                  f"accuracy {_f(m.get('observed_accuracy'))}", ""]
        elif ev["task"] == "regression":
            L += [f"- MAE: **{_f(m.get('mae'))}**  ·  RMSE: {_f(m.get('rmse'))}  ·  "
                  f"R²: {_f(m.get('r2'))}  ·  bias: {_f(m.get('bias'))}", ""]

    trial = results.get("trial")
    if trial:
        L += [f"## Field Trial: {trial.get('trial','')}", "",
              f"- Plots: {trial.get('n_treatment','?')} treatment / "
              f"{trial.get('n_control','?')} control", ""]
        yi = trial.get("yield_improvement")
        if yi:
            sig = "significant (p<0.05)" if yi.get("significant") else "not significant"
            L.append(f"- **Yield improvement: {_f(yi['pct_improvement'],2)}%** "
                     f"(95% CI {yi['ci95']}), p={_f(yi.get('p_value'),4)} — {sig}")
        ws = trial.get("water_savings")
        if ws:
            L.append(f"- **Water savings: {_f(ws['pct_saved'],2)}%** "
                     f"({_f(ws['litres_saved'],0)} L/plot), "
                     f"{'significant' if ws.get('significant') else 'ns'}")
        r = trial.get("roi")
        if r:
            L.append(f"- **ROI: {_f(r['roi_pct'],1)}%** "
                     f"(net ₹{_f(r['mean_net_benefit'],0)}/plot)")
        L.append("")
    return "\n".join(L)


def html_report(results: dict[str, Any], **kw) -> str:
    import html
    md = markdown_report(results, **kw)
    body = html.escape(md)
    return (f"<!doctype html><meta charset='utf-8'><title>Validation Report</title>"
            f"<pre style='font:14px/1.5 ui-monospace,monospace;max-width:900px;"
            f"margin:2rem auto;white-space:pre-wrap'>{body}</pre>")


def save_report(results: dict[str, Any], path: str, *, fmt: str = "md", **kw) -> str:
    text = html_report(results, **kw) if fmt == "html" else markdown_report(results, **kw)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path
