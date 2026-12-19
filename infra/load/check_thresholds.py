"""Locust CSV sonucunu v1.0 eşiklerine göre değerlendirir (S4-FU-2).

    python infra/load/check_thresholds.py infra/load/reports/<koşu>/mara

`<önek>_stats.csv` okunur, `<önek>_summary.md` yazılır. Eşik tutmazsa çıkış kodu 1.

Eşikler (Doküman 1 §6):
  NFR-02  CRUD uçları p95 ≤ 300 ms
  NFR-03  İlk SSE olayı p95 ≤ 2 sn
  NFR-04  20 eşzamanlı iş: en az LOAD_MIN_JOBS (varsayılan 20) iş tamamlandı
  NFR-05  İş başarı oranı ≥ %95; HTTP hata oranı ≤ %1
"""

from __future__ import annotations

import csv
import os
import sys
from dataclasses import dataclass
from pathlib import Path

CRUD = ("GET /reports", "GET /reports/{id}", "GET /research/{id}", "GET /reports/{id}/trace")
CRUD_P95_MS = float(os.environ.get("LOAD_CRUD_P95_MS", "300"))
FIRST_EVENT_P95_MS = float(os.environ.get("LOAD_FIRST_EVENT_P95_MS", "2000"))
MIN_JOBS = int(os.environ.get("LOAD_MIN_JOBS", "20"))
MIN_JOB_SUCCESS = float(os.environ.get("LOAD_MIN_JOB_SUCCESS", "0.95"))
MAX_HTTP_FAIL = float(os.environ.get("LOAD_MAX_HTTP_FAIL", "0.01"))


@dataclass
class Row:
    type: str
    name: str
    count: int
    failures: int
    median: float
    p95: float
    p99: float
    avg: float
    rps: float


def _num(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def read_stats(path: Path) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as fh:
        return [
            Row(
                type=r["Type"],
                name=r["Name"],
                count=int(_num(r["Request Count"])),
                failures=int(_num(r["Failure Count"])),
                median=_num(r["Median Response Time"]),
                p95=_num(r["95%"]),
                p99=_num(r["99%"]),
                avg=_num(r["Average Response Time"]),
                rps=_num(r["Requests/s"]),
            )
            for r in csv.DictReader(fh)
        ]


def evaluate(rows: list[Row]) -> list[tuple[str, str, str, bool]]:
    """(kriter, hedef, ölçülen, geçti mi) listesi."""
    by_name = {(r.type, r.name): r for r in rows if r.name != "Aggregated"}
    checks: list[tuple[str, str, str, bool]] = []

    crud = [r for (t, n), r in by_name.items() if t == "GET" and n in CRUD and r.count]
    worst = max(crud, key=lambda r: r.p95, default=None)
    checks.append(
        (
            "NFR-02 CRUD p95",
            f"≤ {CRUD_P95_MS:.0f} ms",
            f"{worst.p95:.0f} ms ({worst.name})" if worst else "ölçülmedi",
            bool(worst) and worst.p95 <= CRUD_P95_MS,
        )
    )

    first = by_name.get(("JOB", "first SSE event"))
    checks.append(
        (
            "NFR-03 ilk SSE olayı p95",
            f"≤ {FIRST_EVENT_P95_MS / 1000:.0f} sn",
            f"{first.p95 / 1000:.2f} sn (n={first.count})" if first else "ölçülmedi",
            bool(first) and first.p95 <= FIRST_EVENT_P95_MS,
        )
    )

    jobs = by_name.get(("JOB", "job completed"))
    done = (jobs.count - jobs.failures) if jobs else 0
    checks.append(("NFR-04 tamamlanan iş", f"≥ {MIN_JOBS}", str(done), done >= MIN_JOBS))
    rate = done / jobs.count if jobs and jobs.count else 0.0
    checks.append(
        (
            "NFR-05 iş başarı oranı",
            f"≥ %{MIN_JOB_SUCCESS * 100:.0f}",
            f"%{rate * 100:.1f} ({done}/{jobs.count if jobs else 0})",
            rate >= MIN_JOB_SUCCESS,
        )
    )

    http = [r for (t, _), r in by_name.items() if t != "JOB"]
    total = sum(r.count for r in http)
    failed = sum(r.failures for r in http)
    fail_rate = failed / total if total else 1.0
    checks.append(
        (
            "HTTP hata oranı",
            f"≤ %{MAX_HTTP_FAIL * 100:.0f}",
            f"%{fail_rate * 100:.2f} ({failed}/{total})",
            fail_rate <= MAX_HTTP_FAIL,
        )
    )
    return checks


def render(rows: list[Row], checks: list[tuple[str, str, str, bool]], title: str) -> str:
    lines = [
        f"# Yük testi: {title}",
        "",
        "| Kriter | Hedef | Ölçülen | Sonuç |",
        "|---|---|---|---|",
    ]
    lines += [f"| {c} | {t} | {m} | {'✅' if ok else '❌'} |" for c, t, m, ok in checks]
    lines += [
        "",
        "| Tür | Ad | İstek | Hata | Medyan ms | p95 ms | p99 ms | istek/sn |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r.type} | {r.name} | {r.count} | {r.failures} | {r.median:.0f} | {r.p95:.0f} | {r.p99:.0f} | {r.rps:.2f} |"
        for r in rows
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolu (cp1254) ≤ yazamıyor
    if len(argv) != 2:
        print(__doc__)
        return 2
    prefix = Path(argv[1])
    stats = prefix.with_name(prefix.name + "_stats.csv")
    if not stats.exists():
        print(f"bulunamadı: {stats}")
        return 2
    rows = read_stats(stats)
    checks = evaluate(rows)
    summary = render(rows, checks, prefix.parent.name)
    out = prefix.with_name(prefix.name + "_summary.md")
    out.write_text(summary, encoding="utf-8")
    print(summary)
    print(f"Özet: {out}")
    return 0 if all(ok for *_, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
