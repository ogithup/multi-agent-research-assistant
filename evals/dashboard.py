#!/usr/bin/env python3
"""Eval maliyet ve kalite paneli + baseline raporu (S3-FU-4 · sahibi: Furkan).

    # evals/reports/*/summary.json → evals/reports/dashboard.html (tek dosya, tarayıcıda açılır)
    python evals/dashboard.py

    # bir koşudan baseline raporu: evals/reports/baseline-<tarih>.md (repoya girer)
    python evals/dashboard.py --baseline evals/reports/20261214T101500Z-api --spent-usd 0.42

Sahte hedefli (`--target fake`) koşular panele girmez (`--include-fake` ile girer).
Harcamanın doğru kaynağı Anthropic Console'dur (anahtar bazında); panel eval koşusunun
kendi ölçtüğünü gösterir. API sahte modda (USE_FAKE_RUNNER=true) koştuysa oradaki $ sahtedir.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.run_eval import QUALITY_GATE  # noqa: E402

REPORTS = ROOT / "evals" / "reports"


@dataclass(slots=True)
class Run:
    name: str
    path: Path
    meta: dict[str, Any]
    summary: dict[str, Any]

    @property
    def started(self) -> str:
        return str(self.meta.get("started_at") or self.name)

    @property
    def spent_usd(self) -> float:
        s = self.summary
        return float(s.get("cost_total_usd") or 0.0) + float(s.get("judge_cost_usd") or 0.0)


def load_runs(reports: Path = REPORTS, include_fake: bool = False) -> list[Run]:
    runs: list[Run] = []
    for f in sorted(reports.glob("*/summary.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        meta, summary = data.get("meta", {}), data.get("summary", {})
        if meta.get("target") == "fake" and not include_fake:
            continue
        runs.append(Run(f.parent.name, f.parent, meta, summary))
    runs.sort(key=lambda r: r.started)
    return runs


# ---------------- panel ----------------
# (anahtar, başlık, birim, eşik yönü) — her metrik kendi küçük grafiği: tek eksen, tek seri.
TRENDS: list[tuple[str, str, str]] = [
    ("citation_precision", "Atıf doğruluğu (precision)", "oran"),
    ("faithfulness_avg", "Sadakat (1–5)", "puan"),
    ("fabricated_rate", "Uydurma kaynak oranı", "oran"),
    ("citation_recall_avg", "Atıflı iddia oranı (recall)", "oran"),
    ("duration_p50_s", "Süre p50", "sn"),
    ("cost_avg_usd", "İş başına maliyet", "$"),
]


def _fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "evet" if v else "hayır"
    if isinstance(v, int) and unit in {"sn", "$"}:
        v = float(v)
    if isinstance(v, float):
        if unit == "$":
            return f"{v:.3f} $" if v < 10 else f"{v:.1f} $"
        if unit == "oran":
            return f"%{v * 100:.1f}"
        return f"{v:.3g}" + (f" {unit}" if unit in {"sn"} else "")
    return html.escape(str(v))


def _gate_mark(key: str, value: Any) -> str:
    if key not in QUALITY_GATE or value is None:
        return ""
    op, thr = QUALITY_GATE[key]
    ok = value >= thr if op == ">=" else value <= thr
    return (
        '<span class="ok">✓ hedefte</span>'
        if ok
        else f'<span class="bad">✗ hedef {op} {thr:g}</span>'
    )


def _spark(runs: list[Run], key: str, unit: str) -> str:
    """Tek serilik çizgi grafiği (SVG). Kesik çizgi: kalite kapısı eşiği. Nokta başına tooltip."""
    pts = [(i, r.summary.get(key)) for i, r in enumerate(runs)]
    pts = [(i, float(v)) for i, v in pts if v is not None]
    w, h, pad_l, pad_r, pad_t, pad_b = 320, 120, 52, 10, 10, 22
    if not pts:
        return '<p class="muted">Henüz ölçüm yok.</p>'
    thr = QUALITY_GATE.get(key, (None, None))[1]
    vals = [v for _, v in pts] + ([thr] if thr is not None else [])
    lo, hi = min(vals), max(vals)
    if unit in {"oran"}:
        lo, hi = 0.0, max(1.0, hi)
    elif unit == "puan":
        lo, hi = 1.0, 5.0
    else:
        lo = 0.0
        hi = hi * 1.15 or 1.0
    n = max(1, len(runs) - 1)

    def x(i: int) -> float:
        return pad_l + (w - pad_l - pad_r) * (i / n if len(runs) > 1 else 0.5)

    def y(v: float) -> float:
        return pad_t + (h - pad_t - pad_b) * (1 - (v - lo) / ((hi - lo) or 1))

    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(key)} eğilimi">']
    for v in (lo, hi):
        parts.append(
            f'<line class="grid" x1="{pad_l}" x2="{w - pad_r}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
            f'<text class="axis" x="{pad_l - 6}" y="{y(v) + 4:.1f}" text-anchor="end">'
            f"{_fmt(round(v, 2) if unit == '$' else v, unit).replace('.000 $', ' $')}</text>"
        )
    if thr is not None:
        parts.append(
            f'<line class="thr" x1="{pad_l}" x2="{w - pad_r}" y1="{y(thr):.1f}" y2="{y(thr):.1f}"/>'
        )
    if len(pts) > 1:
        d = " ".join(
            f"{'M' if k == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for k, (i, v) in enumerate(pts)
        )
        parts.append(f'<path class="line" d="{d}"/>')
    for i, v in pts:
        tip = f"{runs[i].started} · {_fmt(v, unit)}"
        parts.append(
            f'<g class="pt"><circle class="hit" cx="{x(i):.1f}" cy="{y(v):.1f}" r="10"/>'
            f'<circle class="dot" cx="{x(i):.1f}" cy="{y(v):.1f}" r="4"/>'
            f"<title>{html.escape(tip)}</title></g>"
        )
    last_i, last_v = pts[-1]
    parts.append(
        f'<text class="label" x="{min(x(last_i), w - pad_r - 2):.1f}" y="{h - 6}" '
        f'text-anchor="end">son: {_fmt(last_v, unit)}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


CSS = """
:root{--surface:#fff;--text:#191919;--muted:#666;--grid:#e6e6e6;--series:#257de0;--ok:#006c10;
--bad:#c4161c;--card:#f7f7f7}
@media (prefers-color-scheme:dark){:root{--surface:#191919;--text:#efefef;--muted:#9c9c9c;
--grid:#333;--series:#338ced;--ok:#53c556;--bad:#ff6b6b;--card:#222}}
body{margin:0;padding:24px;font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;
background:var(--surface);color:var(--text)}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 10px}
.muted{color:var(--muted)}.ok{color:var(--ok);font-weight:600}.bad{color:var(--bad);font-weight:600}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px}
.tile{background:var(--card);border-radius:8px;padding:12px 14px}
.tile .v{font-size:24px;font-weight:650;margin:2px 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px}
.chart{background:var(--card);border-radius:8px;padding:10px 12px}.chart h3{font-size:13px;margin:0 0 4px}
svg{width:100%;height:auto;display:block}
.grid{stroke:var(--grid);stroke-width:1}.thr{stroke:var(--muted);stroke-width:1;stroke-dasharray:4 4}
.line{fill:none;stroke:var(--series);stroke-width:2}.dot{fill:var(--series);stroke:var(--card);stroke-width:2}
.hit{fill:transparent}.pt:hover .dot{r:6}
.axis,.label{fill:var(--muted);font-size:11px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid);white-space:nowrap}
th{color:var(--muted);font-weight:600}td.num{text-align:right;font-variant-numeric:tabular-nums}
.wrap{overflow-x:auto}a{color:var(--series)}
"""


def render_dashboard(runs: list[Run]) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    total = sum(r.spent_usd for r in runs)
    questions = sum(int(r.summary.get("n") or 0) for r in runs)
    last = runs[-1] if runs else None
    out = [
        "<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>MARA eval paneli</title><style>{CSS}</style></head><body>",
        "<h1>MARA — eval maliyet ve kalite paneli</h1>",
        f"<p class='muted'>{len(runs)} koşu · {questions} soru · oluşturuldu {now}. "
        "Kesik çizgi: v1.0 kalite kapısı eşiği. Faturanın doğru kaynağı Anthropic Console.</p>",
    ]
    if last is None:
        out.append(
            "<p>Henüz gerçek eval koşusu yok. <code>make eval n=3</code> ile bir koşu yapın.</p>"
        )
        return "".join(out) + "</body></html>"

    s = last.summary
    tiles = [
        ("Eval'lerin toplam harcaması", _fmt(total, "$"), "araştırma + yargıç, tüm koşular"),
        ("Son koşu harcaması", _fmt(last.spent_usd, "$"), last.started),
        (
            "Atıf doğruluğu",
            _fmt(s.get("citation_precision"), "oran"),
            _gate_mark("citation_precision", s.get("citation_precision")),
        ),
        (
            "Sadakat",
            _fmt(s.get("faithfulness_avg"), "puan"),
            _gate_mark("faithfulness_avg", s.get("faithfulness_avg")),
        ),
        (
            "Uydurma kaynak",
            _fmt(s.get("fabricated_rate"), "oran"),
            _gate_mark("fabricated_rate", s.get("fabricated_rate")),
        ),
        (
            "Süre p50",
            _fmt(s.get("duration_p50_s"), "sn"),
            _gate_mark("duration_p50_s", s.get("duration_p50_s")),
        ),
        (
            "İş başına maliyet",
            _fmt(s.get("cost_avg_usd"), "$"),
            _gate_mark("cost_avg_usd", s.get("cost_avg_usd")),
        ),
        (
            "Başarı oranı",
            _fmt(s.get("success_rate"), "oran"),
            _gate_mark("success_rate", s.get("success_rate")),
        ),
    ]
    out.append("<h2>Son koşu</h2><div class='tiles'>")
    for title, value, note in tiles:
        out.append(
            f"<div class='tile'><div class='muted'>{title}</div><div class='v'>{value}</div>"
            f"<div class='muted'>{note}</div></div>"
        )
    out.append("</div>")
    if last.meta.get("judge") == "lexical":
        out.append(
            "<p class='muted'>Son koşunun yargıcı <code>lexical</code>: precision ve sadakat "
            "yaklaşık. Kapı için <code>judge=llm</code> ile ölçün.</p>"
        )

    out.append("<h2>Eğilim</h2><div class='grid2'>")
    for key, title, unit in TRENDS:
        out.append(f"<div class='chart'><h3>{title}</h3>{_spark(runs, key, unit)}</div>")
    out.append("</div>")

    out.append(
        "<h2>Koşular</h2><div class='wrap'><table><thead><tr><th>Koşu</th><th>Soru</th>"
        "<th>Derinlik</th><th>Profil</th><th>Yargıç</th><th>Precision</th><th>Sadakat</th>"
        "<th>Uydurma</th><th>p50</th><th>Ort. $</th><th>Harcanan $</th><th>Kapı</th>"
        "<th>Commit</th></tr></thead><tbody>"
    )
    for r in reversed(runs):
        sm, mt = r.summary, r.meta
        gate = sm.get("quality_gate_passed")
        out.append(
            f"<tr><td><a href='{html.escape(r.name)}/summary.md'>{html.escape(r.started)}</a></td>"
            f"<td class='num'>{sm.get('n')}</td><td>{_fmt(mt.get('depth'))}</td>"
            f"<td>{_fmt(mt.get('llm_profile'))}</td><td>{_fmt(mt.get('judge'))}</td>"
            f"<td class='num'>{_fmt(sm.get('citation_precision'), 'oran')}</td>"
            f"<td class='num'>{_fmt(sm.get('faithfulness_avg'), 'puan')}</td>"
            f"<td class='num'>{_fmt(sm.get('fabricated_rate'), 'oran')}</td>"
            f"<td class='num'>{_fmt(sm.get('duration_p50_s'), 'sn')}</td>"
            f"<td class='num'>{_fmt(sm.get('cost_avg_usd'), '$')}</td>"
            f"<td class='num'>{_fmt(r.spent_usd, '$')}</td>"
            f"<td>{'<span class=ok>✓ geçti</span>' if gate else '<span class=bad>✗ kaldı</span>'}</td>"
            f"<td>{_fmt(mt.get('git_sha'))}</td></tr>"
        )
    out.append("</tbody></table></div></body></html>")
    return "".join(out)


# ---------------- baseline ----------------
def render_baseline(run: Run, spent_usd: float | None, note: str = "") -> str:
    s, m = run.summary, run.meta
    rows = [
        ("Atıf doğruluğu (citation precision)", "citation_precision", "oran"),
        ("Uydurma kaynak oranı", "fabricated_rate", "oran"),
        ("Sadakat (1–5)", "faithfulness_avg", "puan"),
        ("Süre p50", "duration_p50_s", "sn"),
        ("İş başına ortalama maliyet", "cost_avg_usd", "$"),
        ("Başarı oranı", "success_rate", "oran"),
        ("Atıf bütünlüğü", "citation_integrity_avg", "oran"),
        ("Atıfsız sayı oranı", "uncited_numeric_ratio_avg", "oran"),
    ]
    lines = [
        f"# Baseline eval raporu — {run.started[:8]}",
        "",
        f"- Koşu: `{run.name}` · commit `{m.get('git_sha') or '—'}`",
        f"- Soru: {s.get('n')} (`{m.get('dataset')}`) · derinlik `{m.get('depth') or 'veri seti'}` · "
        f"profil `{m.get('llm_profile') or '—'}` · iş başına bütçe {_fmt(m.get('job_budget_usd'), '$')}",
        f"- Yargıç `{m.get('judge')}` · link kontrolü {'açık' if m.get('links') else 'kapalı'}",
        "",
        "## Kalite kapısı (doküman §12)",
        "",
        "| Metrik | Değer | Hedef | Durum |",
        "|---|---|---|---|",
    ]
    for title, key, unit in rows:
        op, thr = QUALITY_GATE[key]
        val = s.get(key)
        status = (
            "—" if val is None else ("✅" if (val >= thr if op == ">=" else val <= thr) else "❌")
        )
        lines.append(f"| {title} | {_fmt(val, unit)} | {op} {thr:g} | {status} |")
    lines += [
        "",
        "## Harcama",
        "",
        f"- Eval'in ölçtüğü: araştırma {_fmt(s.get('cost_total_usd'), '$')} + yargıç "
        f"{_fmt(s.get('judge_cost_usd'), '$')}",
        f"- Anthropic Console'da görülen: {_fmt(spent_usd, '$') if spent_usd is not None else '_(doldurun)_'}",
        f"- Süre p95: {_fmt(s.get('duration_p95_s'), 'sn')} · citation recall "
        f"{_fmt(s.get('citation_recall_avg'), 'oran')} · link geçerliliği "
        f"{_fmt(s.get('link_validity'), 'oran')} ({s.get('links_checked', 0)} link)",
        "",
    ]
    if m.get("judge") == "lexical":
        lines += [
            "> Yargıç `lexical` olduğu için precision ve sadakat yaklaşıktır; kapı kararı için "
            "`judge=llm` ile tekrar ölçülmeli.",
            "",
        ]
    if note:
        lines += ["## Not", "", note, ""]
    detail = run.path / "summary.md"
    if detail.exists():
        lines += ["## Soru bazında", ""]
        body = detail.read_text(encoding="utf-8")
        start = body.find("## Sorular")
        lines.append(body[start:].split("\n", 1)[1].strip() if start >= 0 else "")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--reports", type=Path, default=REPORTS)
    p.add_argument("--out", type=Path)
    p.add_argument("--include-fake", action="store_true")
    p.add_argument("--baseline", type=Path, help="baseline raporu yazılacak koşu klasörü")
    p.add_argument("--spent-usd", type=float, help="Console'da görülen harcama ($)")
    p.add_argument("--note", default="")
    a = p.parse_args(argv)

    if a.baseline:
        f = a.baseline / "summary.json"
        if not f.exists():
            print(f"{f} yok", file=sys.stderr)
            return 2
        data = json.loads(f.read_text(encoding="utf-8"))
        run = Run(a.baseline.name, a.baseline, data.get("meta", {}), data.get("summary", {}))
        out = a.out or a.reports / f"baseline-{run.started[:8]}.md"
        out.write_text(render_baseline(run, a.spent_usd, a.note), encoding="utf-8")
        print(f"Baseline: {out}")
        return 0

    runs = load_runs(a.reports, a.include_fake)
    out = a.out or a.reports / "dashboard.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dashboard(runs), encoding="utf-8")
    print(f"Panel: {out} ({len(runs)} koşu)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
