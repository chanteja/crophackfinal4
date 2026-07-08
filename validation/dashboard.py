"""
validation/dashboard.py — automatic self-contained HTML dashboard.

Renders a results bundle into a single standalone HTML file (inline CSS + SVG,
no external assets or JS) so it opens anywhere and can be emailed or committed.
Includes metric cards, a calibration reliability diagram, a confusion-matrix
heatmap, and field-trial impact bars.
"""

from __future__ import annotations

import time
from typing import Any


def _card(label: str, value: str, sub: str = "", good: bool = True) -> str:
    color = "#1a7f37" if good else "#b35900"
    return (f"<div class='card'><div class='v' style='color:{color}'>{value}</div>"
            f"<div class='l'>{label}</div><div class='s'>{sub}</div></div>")


def _reliability_svg(rows: list[dict]) -> str:
    W, H, pad = 360, 300, 40
    plot = H - 2 * pad
    bars = []
    n_bins = len(rows) or 10
    bw = (W - 2 * pad) / n_bins
    for i, r in enumerate(rows):
        x = pad + i * bw
        acc = r.get("accuracy")
        conf_mid = (i + 0.5) / n_bins
        if acc is None:
            continue
        bh = acc * plot
        bars.append(f"<rect x='{x:.1f}' y='{pad + plot - bh:.1f}' width='{bw*0.8:.1f}' "
                    f"height='{bh:.1f}' fill='#4c9be8' opacity='0.85'/>")
        # perfect-calibration marker
        py = pad + plot - conf_mid * plot
        bars.append(f"<circle cx='{x + bw*0.4:.1f}' cy='{py:.1f}' r='2.5' fill='#b3261e'/>")
    diag = (f"<line x1='{pad}' y1='{pad+plot}' x2='{W-pad}' y2='{pad}' "
            f"stroke='#b3261e' stroke-dasharray='4' stroke-width='1'/>")
    return (f"<svg viewBox='0 0 {W} {H}' class='chart'>"
            f"<text x='{W/2}' y='16' text-anchor='middle' class='ct'>Reliability (confidence vs accuracy)</text>"
            f"{''.join(bars)}{diag}"
            f"<line x1='{pad}' y1='{pad}' x2='{pad}' y2='{pad+plot}' stroke='#888'/>"
            f"<line x1='{pad}' y1='{pad+plot}' x2='{W-pad}' y2='{pad+plot}' stroke='#888'/>"
            f"<text x='{pad}' y='{pad+plot+18}' class='ax'>0</text>"
            f"<text x='{W-pad}' y='{pad+plot+18}' text-anchor='end' class='ax'>1 confidence</text>"
            f"</svg>")


def _confusion_svg(labels: list[str], mat: list[list[int]]) -> str:
    n = len(labels)
    cell, pad = 46, 90
    W = pad + n * cell + 20
    H = pad + n * cell + 20
    mx = max((max(r) for r in mat), default=1) or 1
    parts = [f"<text x='{W/2}' y='16' text-anchor='middle' class='ct'>Confusion matrix</text>"]
    for i in range(n):
        for j in range(n):
            v = mat[i][j]
            inten = v / mx
            fill = f"rgba(76,155,232,{0.15 + 0.85*inten:.2f})"
            x, y = pad + j * cell, pad + i * cell
            parts.append(f"<rect x='{x}' y='{y}' width='{cell-2}' height='{cell-2}' fill='{fill}'/>")
            parts.append(f"<text x='{x+cell/2-1}' y='{y+cell/2+4}' text-anchor='middle' "
                         f"class='cv'>{v}</text>")
        parts.append(f"<text x='{pad-6}' y='{pad+i*cell+cell/2+4}' text-anchor='end' "
                     f"class='cl'>{labels[i][:8]}</text>")
        parts.append(f"<text x='{pad+i*cell+cell/2}' y='{pad-6}' text-anchor='middle' "
                     f"class='cl'>{labels[i][:6]}</text>")
    parts.append(f"<text x='6' y='{H/2}' class='cl'>true</text>")
    parts.append(f"<text x='{W/2}' y='{H-4}' text-anchor='middle' class='cl'>predicted</text>")
    return f"<svg viewBox='0 0 {W} {H}' class='chart'>{''.join(parts)}</svg>"


def _trial_bars_svg(trial: dict) -> str:
    metrics = []
    yi = trial.get("yield_improvement")
    if yi:
        metrics.append(("Yield +%", yi["pct_improvement"], yi.get("significant")))
    ws = trial.get("water_savings")
    if ws:
        metrics.append(("Water saved %", ws["pct_saved"], ws.get("significant")))
    r = trial.get("roi")
    if r:
        metrics.append(("ROI %", min(r["roi_pct"], 200), None))   # clamp for scale
    if not metrics:
        return ""
    W, rowh, pad = 360, 40, 130
    H = 30 + len(metrics) * rowh
    mx = max(abs(v) for _, v, _ in metrics) or 1
    parts = [f"<text x='{W/2}' y='16' text-anchor='middle' class='ct'>Field-trial impact</text>"]
    for i, (name, val, sig) in enumerate(metrics):
        y = 30 + i * rowh
        bw = (val / mx) * (W - pad - 40)
        color = "#1a7f37" if (sig or sig is None) else "#b35900"
        parts.append(f"<text x='{pad-8}' y='{y+16}' text-anchor='end' class='ax'>{name}</text>")
        parts.append(f"<rect x='{pad}' y='{y+4}' width='{max(2,bw):.1f}' height='18' fill='{color}'/>")
        star = " *" if sig else ""
        parts.append(f"<text x='{pad+max(2,bw)+4:.1f}' y='{y+18}' class='ax'>{val:.1f}{star}</text>")
    return f"<svg viewBox='0 0 {W} {H}' class='chart'>{''.join(parts)}</svg>"


def html_dashboard(results: dict[str, Any], *, title: str = "CropDoctor Validation Dashboard") -> str:
    cards, charts = [], []
    for ev in results.get("evaluations", []):
        m = ev["metrics"]
        if ev["task"] == "classification":
            cards.append(_card(f"{ev['dataset']} F1", f"{m.get('macro',{}).get('f1',0):.3f}",
                               f"acc {m.get('accuracy',0):.3f} · n={ev['n']}",
                               m.get('macro',{}).get('f1',0) >= 0.7))
            charts.append(_confusion_svg([str(l) for l in m["labels"]], m["confusion_matrix"]))
        elif ev["task"] == "calibration":
            cards.append(_card("Calibration ECE", f"{m.get('ece',0):.3f}",
                               f"Brier {m.get('brier',0):.3f} · n={ev['n']}",
                               m.get('ece',1) <= 0.1))
            charts.append(_reliability_svg(m["reliability"]))
        elif ev["task"] == "regression":
            cards.append(_card(f"{ev['dataset']} R²", f"{m.get('r2',0):.3f}",
                               f"MAE {m.get('mae',0):.3f} · n={ev['n']}",
                               m.get('r2',0) >= 0.5))

    trial = results.get("trial")
    if trial:
        yi = trial.get("yield_improvement", {})
        ws = trial.get("water_savings", {})
        r = trial.get("roi", {})
        if yi:
            cards.append(_card("Yield uplift", f"+{yi.get('pct_improvement',0):.1f}%",
                               f"p={yi.get('p_value','?')}", yi.get("significant")))
        if ws:
            cards.append(_card("Water saved", f"{ws.get('pct_saved',0):.1f}%",
                               f"{ws.get('litres_saved',0):.0f} L/plot", True))
        if r:
            cards.append(_card("ROI", f"{r.get('roi_pct',0):.0f}%",
                               f"net ₹{r.get('mean_net_benefit',0):.0f}/plot", True))
        charts.append(_trial_bars_svg(trial))

    css = ("body{font:14px/1.5 system-ui,sans-serif;margin:0;background:#f6f8fa;color:#1f2328}"
           ".wrap{max-width:1000px;margin:0 auto;padding:2rem}"
           "h1{font-size:1.5rem}.sub{color:#656d76;margin-bottom:1.5rem}"
           ".cards{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:1.5rem}"
           ".card{background:#fff;border:1px solid #d0d7de;border-radius:10px;padding:14px 18px;min-width:150px}"
           ".card .v{font-size:1.6rem;font-weight:700}.card .l{font-weight:600}.card .s{color:#656d76;font-size:.85rem}"
           ".charts{display:flex;flex-wrap:wrap;gap:16px}"
           ".chart{background:#fff;border:1px solid #d0d7de;border-radius:10px;padding:8px;width:380px}"
           ".ct{font-size:12px;font-weight:600;fill:#1f2328}.ax{font-size:10px;fill:#656d76}"
           ".cv{font-size:11px;fill:#0b3b66}.cl{font-size:10px;fill:#656d76}")
    return (f"<!doctype html><meta charset='utf-8'><title>{title}</title><style>{css}</style>"
            f"<div class='wrap'><h1>{title}</h1>"
            f"<div class='sub'>Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}</div>"
            f"<div class='cards'>{''.join(cards)}</div>"
            f"<div class='charts'>{''.join(charts)}</div></div>")


def save_dashboard(results: dict[str, Any], path: str, **kw) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html_dashboard(results, **kw))
    return path
