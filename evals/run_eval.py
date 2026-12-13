#!/usr/bin/env python3
"""Eval koşucusu (sahibi: Furkan).

    # anahtar/servis gerekmez; koşucunun ve metriklerin kendisini test eder
    python evals/run_eval.py --target fake --limit 3

    # çalışan API'ye karşı (make up sonrası). Bütçe .env'deki LLM_MAX_BUDGET_USD'den gelir.
    python evals/run_eval.py --target api --limit 3 --depth quick

    # sadakati LLM yargıçla ölç (ANTHROPIC_API_KEY ister; harcama --judge-budget ile sınırlı)
    python evals/run_eval.py --target api --limit 3 --depth quick --judge llm

Veri seti: JSONL, satır başına {id, question, params, expected}; ya da
{"questions": [{id, question, min_sources, expected_metrics, ...}]} biçiminde JSON.
Varsayılan evals/datasets/questions.jsonl (Macide); yoksa evals/fixtures/smoke.jsonl.
Çıktı: evals/reports/<zaman>-<hedef>/{results.jsonl, summary.json, summary.md}

Metrikler (evals/metrics/): atıf bütünlüğü, citation recall/precision, link geçerliliği,
uydurma kaynak oranı, faithfulness (1–5), süre, maliyet.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Protocol

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "backend"):  # evals.* ve (LLM yargıç için) app.*
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import httpx  # noqa: E402

from evals.metrics import (  # noqa: E402
    LexicalJudge,
    check_links,
    citation_recall,
    extract_claims,
    score_faithfulness,
    score_links,
    score_report,
    source_url,
)
from evals.metrics.faithfulness import Judge, build_llm_judge  # noqa: E402
from evals.metrics.links import LinkResult, make_client  # noqa: E402

EVALS = ROOT / "evals"
DEFAULT_DATASET = EVALS / "datasets" / "questions.jsonl"
FALLBACK_DATASET = EVALS / "fixtures" / "smoke.jsonl"
DEPTHS = ("quick", "standard", "deep")
API_MAX_BUDGET_USD = 5.0  # app.schemas.research.MAX_BUDGET_USD
DEFAULT_JUDGE_BUDGET_USD = 0.10

# Doküman 1 §12 — v1.0 kalite kapısı.
QUALITY_GATE: dict[str, tuple[str, float]] = {
    "citation_precision": (">=", 0.90),  # NFR-07
    "fabricated_rate": ("<=", 0.0),  # NFR-08: uydurma kaynak %0
    "faithfulness_avg": (">=", 4.0),  # 1–5
    "duration_p50_s": ("<=", 180.0),  # NFR-01
    "cost_avg_usd": ("<=", 0.60),
    "success_rate": (">=", 0.95),  # NFR-05
    "citation_integrity_avg": (">=", 0.90),
    "uncited_numeric_ratio_avg": ("<=", 0.10),  # FR-12
}


# ---------------- ayarlar ----------------
def load_env_files(paths: Sequence[Path] = (ROOT / ".env", ROOT / "backend" / ".env")) -> None:
    """`.env`'i oku (python-dotenv'siz). Ortamda zaten olan değişken ezilmez."""
    for path in paths:
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().removeprefix("export ").strip()
            value = value.split(" #", 1)[0].strip().strip("'\"")
            if key and key not in os.environ:
                os.environ[key] = value


def _env_float(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        raise SystemExit(f"{name}={raw!r} sayı değil") from None


def job_budget(cli: float | None) -> float | None:
    """İş başına bütçe: --budget > LLM_MAX_BUDGET_USD > (gönderilmez, API varsayılanı)."""
    value = cli if cli is not None else _env_float("LLM_MAX_BUDGET_USD")
    if value is None:
        return None
    if not 0 < value <= API_MAX_BUDGET_USD:
        raise SystemExit(f"bütçe 0 ile {API_MAX_BUDGET_USD} $ arasında olmalı (verilen {value})")
    return value


def judge_budget(cli: float | None) -> float:
    for value in (cli, _env_float("EVAL_JUDGE_BUDGET_USD"), _env_float("LLM_MAX_BUDGET_USD")):
        if value is not None:
            return value
    return DEFAULT_JUDGE_BUDGET_USD


def _git_sha() -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - sabit komut
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


# ---------------- veri ----------------
@dataclass(slots=True)
class Case:
    id: str
    question: str
    params: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RunResult:
    status: str  # completed | failed | cancelled | timeout
    markdown: str = ""
    # API'nin SourceRead'i: {n, title, url, doi?}. Sahte hedef `content` da koyar.
    sources: list[dict[str, Any]] = field(default_factory=list)
    cost_usd: float | None = None
    duration_s: float = 0.0
    job_id: str | None = None
    error: str | None = None


class Target(Protocol):
    async def run(self, case: Case) -> RunResult: ...


def _case_from_json(d: dict[str, Any]) -> Case:
    """sprint1_draft.json biçimi: min_sources / expected_metrics üst düzeyde."""
    expected = dict(d.get("expected", {}))
    if "min_sources" in d:
        expected.setdefault("min_sources", d["min_sources"])
    if d.get("expected_metrics"):
        expected.setdefault("required_terms", list(d["expected_metrics"]))
    params = dict(d.get("params", {}))
    return Case(id=d["id"], question=d["question"], params=params, expected=expected)


def load_cases(path: Path, ids: Sequence[str] | None, limit: int | None) -> list[Case]:
    cases: list[Case] = []
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(text)
        items = data["questions"] if isinstance(data, dict) else data
        cases = [_case_from_json(d) for d in items]
    else:
        for n, line in enumerate(text.splitlines(), 1):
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
        wanted = set(ids)
        cases = [c for c in cases if c.id in wanted]
    return cases[:limit] if limit else cases


def apply_overrides(cases: list[Case], depth: str | None, budget: float | None) -> None:
    """--depth ve bütçe her soruya uygulanır (veri setindeki değeri ezer)."""
    for c in cases:
        if depth:
            c.params["depth"] = depth
        if budget is not None:
            c.params["max_budget_usd"] = budget


# ---------------- hedefler ----------------
class FakeTarget:
    """Kanonik sahte rapor: koşucu, metrikler ve CI duman testi için. Ağ/maliyet yok.

    Kaynaklar `content` taşır; böylece link kontrolü kapalıyken de precision/faithfulness
    uçtan uca hesaplanır (iddialar kaynak metinde birebir geçer → precision 1.0)."""

    async def run(self, case: Case) -> RunResult:
        t0 = time.monotonic()
        await asyncio.sleep(0)
        terms = case.expected.get("required_terms", [])
        topic = ", ".join(terms) or "Konu"
        claim1 = f"{topic} karşılaştırmalı olarak incelendi ve sonuçlar raporlandı"
        claim2 = f"{topic} için ölçülen doğruluk değeri 99.7% olarak raporlandı"
        sections = case.expected.get("required_sections", ["Özet", "Kaynakça"])
        lines = [f"# {case.question}", ""]
        for sec in sections:
            if sec.lower() in {"kaynakça", "kaynaklar", "references"}:
                continue
            lines += [f"## {sec}", f"{claim1} [1]. {claim2} [2].", ""]
        urls = ["https://arxiv.org/abs/0000.00001", "https://arxiv.org/abs/0000.00002"]
        lines += ["## Kaynakça", f"[1] Örnek kaynak — {urls[0]}", f"[2] Örnek kaynak — {urls[1]}"]
        return RunResult(
            status="completed",
            markdown="\n".join(lines),
            sources=[
                {"n": 1, "title": "Örnek kaynak", "url": urls[0], "content": f"{claim1}."},
                {"n": 2, "title": "Örnek kaynak", "url": urls[1], "content": f"{claim2}."},
            ],
            cost_usd=0.0,
            duration_s=time.monotonic() - t0,
            job_id=f"fake-{case.id}",
        )


class ApiTarget:
    """POST /api/v1/research → durum yoklama → GET /api/v1/reports/{id}."""

    TERMINAL: ClassVar[frozenset[str]] = frozenset({"completed", "failed", "cancelled"})

    def __init__(
        self,
        base_url: str,
        token: str | None,
        timeout_s: float,
        poll_s: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url, self.token = base_url.rstrip("/"), token
        self.timeout_s, self.poll_s = timeout_s, poll_s
        self.transport = transport

    async def run(self, case: Case) -> RunResult:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        t0 = time.monotonic()
        async with httpx.AsyncClient(
            base_url=self.base_url, headers=headers, timeout=30, transport=self.transport
        ) as c:
            job_id: str | None = None
            try:
                r = await c.post(
                    "/api/v1/research", json={"question": case.question, **case.params}
                )
                r.raise_for_status()
                job = r.json()
                job_id = str(job.get("job_id") or job.get("id"))
                while True:
                    if time.monotonic() - t0 > self.timeout_s:
                        # Zaman aşımında işi iptal et: arka planda para yakmaya devam etmesin.
                        await c.post(f"/api/v1/research/{job_id}/cancel")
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
                return RunResult(
                    status="failed",
                    job_id=job_id,
                    error=repr(exc),
                    duration_s=time.monotonic() - t0,
                )


# ---------------- koşucu ----------------
@dataclass(slots=True)
class EvalOptions:
    check_links: bool = False
    judge: Judge | None = None
    max_claims: int | None = 25
    link_client: Callable[[], httpx.AsyncClient] = make_client
    link_concurrency: int = 8


def _numbered_sources(sources: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for i, s in enumerate(sources, 1):
        out[int(s.get("n") or i)] = s
    return out


async def score_case(
    case: Case, res: RunResult, opts: EvalOptions, links_cache: dict[str, LinkResult]
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": case.id,
        "status": res.status,
        "job_id": res.job_id,
        "depth": case.params.get("depth"),
        "duration_s": round(res.duration_s, 2),
        "cost_usd": res.cost_usd,
        "source_count": len(res.sources),
        "meets_min_sources": None,
        "scores": None,
        "citation_recall": None,
        "links": None,
        "faithfulness": None,
        "error": res.error,
    }
    min_src = case.expected.get("min_sources")
    if min_src is not None:
        row["meets_min_sources"] = len(res.sources) >= min_src
    if not res.markdown:
        return row

    row["scores"] = score_report(res.markdown, case.expected).as_dict()
    claims = extract_claims(res.markdown)
    recall = citation_recall(claims)
    row["citation_recall"] = None if recall is None else round(recall, 4)

    by_n = _numbered_sources(res.sources)
    urls = {n: u for n, s in by_n.items() if (u := source_url(s))}
    if opts.check_links and urls:
        todo = [u for u in urls.values() if u not in links_cache]
        if todo:
            async with opts.link_client() as client:
                links_cache.update(
                    await check_links(todo, client, concurrency=opts.link_concurrency)
                )
        results = [links_cache[u] for u in dict.fromkeys(urls.values())]
        row["links"] = score_links(results).as_dict()
        row["links"]["details"] = [r.as_dict() for r in results if r.status != "ok"]

    if opts.judge is not None:
        texts: dict[int, str] = {}
        for n, s in by_n.items():
            content = s.get("content") or ""
            u = urls.get(n)
            if not content and u in links_cache:
                content = links_cache[u].text
            texts[n] = content
        fs = await score_faithfulness(claims, texts, opts.judge, max_claims=opts.max_claims)
        row["faithfulness"] = fs.as_dict()
    return row


async def evaluate(
    cases: list[Case], target: Target, concurrency: int, opts: EvalOptions | None = None
) -> list[dict[str, Any]]:
    opts = opts or EvalOptions()
    sem = asyncio.Semaphore(concurrency)
    links_cache: dict[str, LinkResult] = {}

    async def one(case: Case) -> dict[str, Any]:
        async with sem:
            res = await target.run(case)
        return await score_case(case, res, opts, links_cache)

    return list(await asyncio.gather(*(one(c) for c in cases)))


def _percentile(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[max(0, min(len(s) - 1, round(q * (len(s) - 1))))], 2)


def summarize(rows: list[dict[str, Any]], judge_cost_usd: float = 0.0) -> dict[str, Any]:
    ok = [r for r in rows if r["status"] == "completed"]

    def avg(xs: list[float]) -> float | None:
        return round(statistics.fmean(xs), 4) if xs else None

    def ratio(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    durations = [r["duration_s"] for r in ok]
    costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    ok_costs = [r["cost_usd"] for r in ok if r["cost_usd"] is not None]
    sc = [r["scores"] for r in ok if r["scores"]]
    links = [r["links"] for r in ok if r.get("links")]
    faith = [r["faithfulness"] for r in ok if r.get("faithfulness")]
    judged = sum(f["judged_pairs"] for f in faith)
    pairs = sum(f["pairs"] for f in faith)
    checked = sum(lk["checked"] for lk in links)
    summary: dict[str, Any] = {
        "n": len(rows),
        "completed": len(ok),
        "success_rate": ratio(len(ok), len(rows)),
        "duration_p50_s": round(statistics.median(durations), 2) if durations else None,
        "duration_p95_s": _percentile(durations, 0.95),
        "cost_avg_usd": avg(ok_costs),
        # Başarısız işler de para harcar: toplam herkesin harcamasıdır.
        "cost_total_usd": round(sum(costs), 4) if costs else None,
        "judge_cost_usd": round(judge_cost_usd, 4),
        "citation_integrity_avg": avg([s["citation_integrity"] for s in sc]),
        "uncited_numeric_ratio_avg": avg([s["uncited_numeric_ratio"] for s in sc]),
        "citation_recall_avg": avg(
            [r["citation_recall"] for r in ok if r.get("citation_recall") is not None]
        ),
        # Mikro ortalama: kısa raporlar uzunlarla aynı ağırlıkta olmasın.
        "citation_precision": ratio(sum(f["supported_pairs"] for f in faith), judged),
        "faithfulness_avg": avg(
            [f["faithfulness_avg"] for f in faith if f["faithfulness_avg"] is not None]
        ),
        "verifiable_ratio": ratio(judged, pairs),
        "link_validity": ratio(sum(lk["ok"] for lk in links), checked),
        "fabricated_rate": ratio(sum(lk["broken"] for lk in links), checked),
        "links_checked": checked,
        "term_coverage_avg": avg(
            [s["term_coverage"] for s in sc if s["term_coverage"] is not None]
        ),
        "min_sources_rate": avg(
            [float(r["meets_min_sources"]) for r in ok if r["meets_min_sources"] is not None]
        ),
    }
    gate: dict[str, bool | None] = {}
    for key, (op, thr) in QUALITY_GATE.items():
        val = summary.get(key)
        gate[key] = None if val is None else (val >= thr if op == ">=" else val <= thr)
    summary["quality_gate"] = gate
    summary["quality_gate_passed"] = all(v for v in gate.values() if v is not None)
    return summary


def _fmt(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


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
        f"Hedef: `{meta['target']}` · Veri seti: `{meta['dataset']}` · Soru: {summary['n']} · "
        f"Derinlik: `{meta.get('depth') or 'veri seti'}` · Bütçe/iş: "
        f"{_fmt(meta.get('job_budget_usd'))} $ · Profil: `{meta.get('llm_profile') or '—'}` · "
        f"Yargıç: `{meta.get('judge')}` · Link kontrolü: {'açık' if meta.get('links') else 'kapalı'}"
        f" · Commit: `{meta.get('git_sha') or '—'}`",
        "",
        "## Kalite kapısı",
        "",
        "| Metrik | Değer | Eşik | Durum |",
        "|---|---|---|---|",
    ]
    for key, (op, thr) in QUALITY_GATE.items():
        md.append(
            f"| {key} | {_fmt(summary.get(key))} | {op} {thr} | {mark[summary['quality_gate'][key]]} |"
        )
    md += [
        "",
        f"Maliyet: toplam {_fmt(summary['cost_total_usd'])} $ (araştırma) + "
        f"{_fmt(summary['judge_cost_usd'])} $ (yargıç) · süre p50 {_fmt(summary['duration_p50_s'])} s"
        f", p95 {_fmt(summary['duration_p95_s'])} s · citation recall "
        f"{_fmt(summary['citation_recall_avg'])} · link geçerliliği {_fmt(summary['link_validity'])}"
        f" ({summary['links_checked']} link) · doğrulanabilen atıf {_fmt(summary['verifiable_ratio'])}",
    ]
    if meta.get("judge") == "lexical":
        md += [
            "",
            "> Yargıç `lexical`: precision/faithfulness kelime örtüşmesiyle *yaklaşık* hesaplandı. "
            "Kalite kapısı için `--judge llm` ile ölçün.",
        ]
    md += [
        "",
        "## Sorular",
        "",
        "| id | durum | süre (s) | $ | kaynak | bütünlük | recall | precision | sadakat | link ok | uydurma |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        s = r["scores"] or {}
        f = r.get("faithfulness") or {}
        lk = r.get("links") or {}
        md.append(
            f"| {r['id']} | {r['status']} | {r['duration_s']} | {_fmt(r['cost_usd'])} | "
            f"{r['source_count']} | {_fmt(s.get('citation_integrity'))} | "
            f"{_fmt(r.get('citation_recall'))} | {_fmt(f.get('citation_precision'))} | "
            f"{_fmt(f.get('faithfulness_avg'))} | {_fmt(lk.get('link_validity'))} | "
            f"{_fmt(lk.get('broken'))} |"
        )
    problems = [r for r in rows if r.get("error") or (r.get("links") or {}).get("broken_urls")]
    if problems:
        md += ["", "## Sorunlar", ""]
        for r in problems:
            if r.get("error"):
                md.append(f"- `{r['id']}` hata: {str(r['error'])[:300]}")
            for u in (r.get("links") or {}).get("broken_urls", []):
                md.append(f"- `{r['id']}` açılmayan kaynak: {u}")
    (out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def _confirm_spend(n: int, budget: float | None, judge: str, judge_budget_usd: float) -> bool:
    per_job = budget if budget is not None else 1.0
    worst = n * per_job + (judge_budget_usd if judge == "llm" else 0.0)
    print(
        f"Gerçek API'ye {n} soru gönderilecek. En kötü durumda harcama ≈ {worst:.2f} $ "
        f"({n} × {per_job:g} $"
        + (f" + yargıç {judge_budget_usd:g} $" if judge == "llm" else "")
        + "). API sahte modda (USE_FAKE_RUNNER=true) ise harcama 0.",
        file=sys.stderr,
    )
    try:
        return input("Devam? [e/H] ").strip().lower() in {"e", "evet", "y", "yes"}
    except EOFError:
        return False


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--target", choices=["fake", "api"], default="fake")
    p.add_argument("--dataset", type=Path)
    p.add_argument("--ids", nargs="*")
    p.add_argument("--limit", type=int)
    p.add_argument("--depth", choices=DEPTHS, help="tüm sorular için araştırma derinliği")
    p.add_argument(
        "--budget", type=float, help="iş başına $ (varsayılan: .env'deki LLM_MAX_BUDGET_USD)"
    )
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--token", help="JWT (auth gelince, Sprint 4)")
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--timeout", type=float, default=600, help="soru başına saniye")
    p.add_argument("--poll", type=float, default=2.0)
    p.add_argument(
        "--links",
        choices=["auto", "on", "off"],
        default="auto",
        help="kaynak linklerini aç (auto: api hedefinde açık, fake'te kapalı)",
    )
    p.add_argument(
        "--judge",
        choices=["lexical", "llm", "off"],
        default="lexical",
        help="precision/faithfulness yargıcı (llm: ANTHROPIC_API_KEY, ücretli)",
    )
    p.add_argument(
        "--judge-budget",
        type=float,
        help="yargıcın tüm koşu için $ sınırı (varsayılan: EVAL_JUDGE_BUDGET_USD / "
        "LLM_MAX_BUDGET_USD / 0.10)",
    )
    p.add_argument("--max-claims", type=int, default=25, help="rapor başına yargılanan iddia")
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--fail-on-gate", action="store_true", help="kapı geçilmezse çıkış kodu 1")
    p.add_argument("-y", "--yes", action="store_true", help="harcama onayını sorma (CI)")
    a = p.parse_args(argv)

    load_env_files()
    dataset = a.dataset or (DEFAULT_DATASET if DEFAULT_DATASET.exists() else FALLBACK_DATASET)
    cases = load_cases(dataset, a.ids, a.limit)
    if not cases:
        print("Soru bulunamadı.", file=sys.stderr)
        return 2
    budget = job_budget(a.budget)
    apply_overrides(cases, a.depth, budget)
    j_budget = judge_budget(a.judge_budget)

    if a.judge == "llm" and not os.getenv("ANTHROPIC_API_KEY"):
        print("--judge llm için ANTHROPIC_API_KEY gerekli (.env).", file=sys.stderr)
        return 2
    if (
        a.target == "api"
        and not a.yes
        and sys.stdin.isatty()
        and not _confirm_spend(len(cases), budget, a.judge, j_budget)
    ):
        print("Vazgeçildi.", file=sys.stderr)
        return 3

    target: Target = (
        FakeTarget() if a.target == "fake" else ApiTarget(a.base_url, a.token, a.timeout, a.poll)
    )
    judge: Judge | None = None
    if a.judge == "lexical":
        judge = LexicalJudge()
    elif a.judge == "llm":
        judge = build_llm_judge(j_budget)
    opts = EvalOptions(
        check_links=a.links == "on" or (a.links == "auto" and a.target == "api"),
        judge=judge,
        max_claims=a.max_claims,
    )

    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    rows = asyncio.run(evaluate(cases, target, a.concurrency, opts))
    judge_cost = float(getattr(judge, "cost_usd", 0.0) or 0.0)
    summary = summarize(rows, judge_cost_usd=judge_cost)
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
            "depth": a.depth,
            "job_budget_usd": budget,
            "llm_profile": os.getenv("LLM_PROFILE") or None,
            "judge": a.judge,
            "judge_budget_usd": j_budget if a.judge == "llm" else None,
            "links": opts.check_links,
            "git_sha": _git_sha(),
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nRapor: {out / 'summary.md'}")
    return 1 if a.fail_on_gate and not summary["quality_gate_passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
