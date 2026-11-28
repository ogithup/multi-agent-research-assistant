#!/usr/bin/env python3
"""Eval koşucusu (S1 iskeleti — sahibi: Furkan).

    # anahtar/servis gerekmez; koşucunun kendisini test eder
    python evals/run_eval.py --target fake --limit 3

    # çalışan API'ye karşı (make up sonrası)
    python evals/run_eval.py --target api --base-url http://localhost:8000 --limit 5

Veri seti: JSONL, satır başına {id, question, params, expected}. Varsayılan
evals/datasets/questions.jsonl (Macide); yoksa evals/fixtures/smoke.jsonl.
Çıktı: evals/reports/<zaman>/{results.jsonl, summary.json, summary.md}

S3'te (S3-FU-1) citation precision/recall, link doğrulama ve faithfulness
metrikleri evals/metrics/ altına eklenip burada `score_*` olarak çağrılacak.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Protocol

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.metrics import score_report  # noqa: E402

EVALS = ROOT / "evals"
DEFAULT_DATASET = EVALS / "datasets" / "questions.jsonl"
FALLBACK_DATASET = EVALS / "fixtures" / "smoke.jsonl"

# Doküman 1 §12 — v1.0 kalite kapısı. S1'de ölçülebilenler işaretli; diğerleri S3.
QUALITY_GATE: dict[str, tuple[str, float]] = {
    "citation_integrity_avg": (">=", 0.90),  # S3'te citation_precision ile değişir
    "uncited_numeric_ratio_avg": ("<=", 0.10),
    "duration_p50_s": ("<=", 180.0),
    "cost_avg_usd": ("<=", 0.60),
    "success_rate": (">=", 0.95),
}


@dataclass(slots=True)
class Case:
    id: str
    question: str
    params: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RunResult:
    status: str  # completed | failed | timeout
    markdown: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)
    cost_usd: float | None = None
    duration_s: float = 0.0
    job_id: str | None = None
    error: str | None = None


class Target(Protocol):
    async def run(self, case: Case) -> RunResult: ...


# ---------------- hedefler ----------------
class FakeTarget:
    """Kanonik sahte rapor üretir: koşucu, metrikler ve CI duman testi için."""

    async def run(self, case: Case) -> RunResult:
        t0 = time.monotonic()
        await asyncio.sleep(0)
        terms = case.expected.get("required_terms", [])
        sections = case.expected.get("required_sections", ["Özet", "Kaynakça"])
        lines = [f"# {case.question}", ""]
        for sec in sections:
            if sec.lower() in {"kaynakça", "kaynaklar", "references"}:
                continue
            lines += [
                f"## {sec}",
                f"{', '.join(terms) or 'Konu'} incelendi [1]. Ölçülen değer 99.7% oldu [2].",
                "",
            ]
        lines += [
            "## Kaynakça",
            "[1] Örnek kaynak — https://arxiv.org/abs/0000.00001",
            "[2] Örnek kaynak — https://arxiv.org/abs/0000.00002",
        ]
        return RunResult(
            status="completed",
            markdown="\n".join(lines),
            sources=[
                {"url": "https://arxiv.org/abs/0000.00001"},
                {"url": "https://arxiv.org/abs/0000.00002"},
            ],
            cost_usd=0.0,
            duration_s=time.monotonic() - t0,
            job_id=f"fake-{case.id}",
        )


class ApiTarget:
    """POST /api/v1/research → durum yoklama → GET /api/v1/reports/{id}.

    Alan adları docs/api/openapi.json (Muhammed) donunca netleşir; şu an
    toleranslı okunuyor: job_id|id, status, report_id, markdown, sources, cost_usd.
    """

    TERMINAL: ClassVar[frozenset[str]] = frozenset({"completed", "failed", "cancelled"})

    def __init__(self, base_url: str, token: str | None, timeout_s: float, poll_s: float) -> None:
        self.base_url, self.token = base_url.rstrip("/"), token
        self.timeout_s, self.poll_s = timeout_s, poll_s

    async def run(self, case: Case) -> RunResult:
        import httpx

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        t0 = time.monotonic()
        async with httpx.AsyncClient(base_url=self.base_url, headers=headers, timeout=30) as c:
            try:
                r = await c.post(
                    "/api/v1/research", json={"question": case.question, **case.params}
                )
                r.raise_for_status()
                job = r.json()
                job_id = str(job.get("job_id") or job.get("id"))
                while True:
                    if time.monotonic() - t0 > self.timeout_s:
                        return RunResult(
                            status="timeout", job_id=job_id, duration_s=time.monotonic() - t0
                        )
                    st = (await c.get(f"/api/v1/research/{job_id}")).json()
                    if st.get("status") in self.TERMINAL:
                        break
                    await asyncio.sleep(self.poll_s)
                duration = time.monotonic() - t0
                if st.get("status") != "completed":
                    return RunResult(
                        status=str(st.get("status")),
                        job_id=job_id,
                        duration_s=duration,
                        cost_usd=st.get("cost_usd"),
                        error=json.dumps(st.get("error"), ensure_ascii=False),
                    )
                rid = st.get("report_id") or job_id
                rep = (await c.get(f"/api/v1/reports/{rid}")).json()
                return RunResult(
                    status="completed",
                    job_id=job_id,
                    duration_s=duration,
                    markdown=rep.get("markdown", ""),
                    sources=rep.get("sources", []),
                    cost_usd=rep.get("cost_usd", st.get("cost_usd")),
                )
            except Exception as exc:  # tek soru hatası tüm eval'i düşürmez
                return RunResult(status="failed", error=repr(exc), duration_s=time.monotonic() - t0)


# ---------------- koşucu ----------------
def load_cases(path: Path, ids: Sequence[str] | None, limit: int | None) -> list[Case]:
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        try:
            d = json.loads(line)
            cases.append(
                Case(
                    id=d["id"],
                    question=d["question"],
                    params=d.get("params", {}),
                    expected=d.get("expected", {}),
                )
            )
        except (json.JSONDecodeError, KeyError) as exc:
            raise SystemExit(f"{path}:{n}: geçersiz satır ({exc})") from exc
    if ids:
        cases = [c for c in cases if c.id in set(ids)]
    return cases[:limit] if limit else cases


async def evaluate(cases: list[Case], target: Target, concurrency: int) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(concurrency)

    async def one(case: Case) -> dict[str, Any]:
        async with sem:
            res = await target.run(case)
        scores = score_report(res.markdown, case.expected).as_dict() if res.markdown else None
        min_src = case.expected.get("min_sources")
        return {
            "id": case.id,
            "status": res.status,
            "job_id": res.job_id,
            "duration_s": round(res.duration_s, 2),
            "cost_usd": res.cost_usd,
            "source_count": len(res.sources),
            "meets_min_sources": None if min_src is None else len(res.sources) >= min_src,
            "scores": scores,
            "error": res.error,
        }

    return await asyncio.gather(*(one(c) for c in cases))


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in rows if r["status"] == "completed"]

    def avg(xs: list[float]) -> float | None:
        return round(statistics.fmean(xs), 4) if xs else None

    durations = [r["duration_s"] for r in ok]
    costs = [r["cost_usd"] for r in ok if r["cost_usd"] is not None]
    sc = [r["scores"] for r in ok if r["scores"]]
    summary: dict[str, Any] = {
        "n": len(rows),
        "completed": len(ok),
        "success_rate": round(len(ok) / len(rows), 4) if rows else None,
        "duration_p50_s": round(statistics.median(durations), 2) if durations else None,
        "duration_p95_s": (
            round(sorted(durations)[max(0, int(len(durations) * 0.95) - 1)], 2)
            if durations
            else None
        ),
        "cost_avg_usd": avg(costs),
        "citation_integrity_avg": avg([s["citation_integrity"] for s in sc]),
        "uncited_numeric_ratio_avg": avg([s["uncited_numeric_ratio"] for s in sc]),
        "term_coverage_avg": avg(
            [s["term_coverage"] for s in sc if s["term_coverage"] is not None]
        ),
        "min_sources_rate": avg(
            [float(r["meets_min_sources"]) for r in ok if r["meets_min_sources"] is not None]
        ),
    }
    gate = {}
    for key, (op, thr) in QUALITY_GATE.items():
        val = summary.get(key)
        gate[key] = None if val is None else (val >= thr if op == ">=" else val <= thr)
    summary["quality_gate"] = gate
    summary["quality_gate_passed"] = all(v for v in gate.values() if v is not None)
    return summary


def write_report(
    out: Path, rows: list[dict[str, Any]], summary: dict[str, Any], meta: dict[str, Any]
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    (out / "summary.json").write_text(
        json.dumps({"meta": meta, "summary": summary}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    mark = {True: "✅", False: "❌", None: "—"}
    md = [
        f"# Eval raporu — {meta['started_at']}",
        "",
        f"Hedef: `{meta['target']}` · Veri seti: `{meta['dataset']}` · Soru: {summary['n']}",
        "",
        "## Kalite kapısı",
        "",
        "| Metrik | Değer | Eşik | Durum |",
        "|---|---|---|---|",
    ]
    for key, (op, thr) in QUALITY_GATE.items():
        status = mark[summary["quality_gate"][key]]
        md.append(f"| {key} | {summary.get(key)} | {op} {thr} | {status} |")
    md += [
        "",
        "## Sorular",
        "",
        "| id | durum | süre (s) | $ | kaynak | atıf bütünlüğü | sayı/atıfsız |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        s = r["scores"] or {}
        md.append(
            f"| {r['id']} | {r['status']} | {r['duration_s']} | {r['cost_usd']} | "
            f"{r['source_count']} | {s.get('citation_integrity', '—')} | "
            f"{s.get('uncited_numeric_ratio', '—')} |"
        )
    (out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--target", choices=["fake", "api"], default="fake")
    p.add_argument("--dataset", type=Path)
    p.add_argument("--ids", nargs="*")
    p.add_argument("--limit", type=int)
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--token", help="JWT (auth gelince, Sprint 4)")
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--timeout", type=float, default=600, help="soru başına saniye")
    p.add_argument("--poll", type=float, default=2.0)
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--fail-on-gate", action="store_true", help="kapı geçilmezse çıkış kodu 1")
    a = p.parse_args(argv)

    dataset = a.dataset or (DEFAULT_DATASET if DEFAULT_DATASET.exists() else FALLBACK_DATASET)
    cases = load_cases(dataset, a.ids, a.limit)
    if not cases:
        print("Soru bulunamadı.", file=sys.stderr)
        return 2
    target: Target = (
        FakeTarget() if a.target == "fake" else ApiTarget(a.base_url, a.token, a.timeout, a.poll)
    )

    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    rows = asyncio.run(evaluate(cases, target, a.concurrency))
    summary = summarize(rows)
    out = a.out_dir or EVALS / "reports" / f"{started}-{a.target}"
    write_report(
        out,
        rows,
        summary,
        {
            "started_at": started,
            "target": a.target,
            "dataset": str(dataset.relative_to(ROOT))
            if dataset.is_relative_to(ROOT)
            else str(dataset),
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nRapor: {out / 'summary.md'}")
    return 1 if a.fail_on_gate and not summary["quality_gate_passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
