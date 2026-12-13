import json
from pathlib import Path
from typing import Any

from evals import dashboard


def _run(reports: Path, name: str, target: str = "api", **summary: Any) -> Path:
    d = reports / name
    d.mkdir(parents=True)
    base = {
        "n": 3,
        "success_rate": 1.0,
        "citation_precision": 0.92,
        "citation_recall_avg": 0.8,
        "faithfulness_avg": 4.3,
        "fabricated_rate": 0.0,
        "duration_p50_s": 120.0,
        "duration_p95_s": 170.0,
        "cost_avg_usd": 0.2,
        "cost_total_usd": 0.6,
        "judge_cost_usd": 0.04,
        "citation_integrity_avg": 1.0,
        "uncited_numeric_ratio_avg": 0.0,
        "quality_gate_passed": True,
        **summary,
    }
    meta = {
        "started_at": name.split("-")[0],
        "target": target,
        "dataset": "evals/fixtures/smoke.jsonl",
        "depth": "quick",
        "llm_profile": "haiku",
        "judge": "llm",
        "links": True,
        "git_sha": "abc1234",
        "job_budget_usd": 0.25,
    }
    (d / "summary.json").write_text(json.dumps({"meta": meta, "summary": base}), encoding="utf-8")
    (d / "summary.md").write_text(
        "# x\n\n## Sorular\n\n| id | durum |\n|---|---|\n| q1 | completed |\n", encoding="utf-8"
    )
    return d


def test_dashboard_skips_fake_runs_and_sums_spend(tmp_path: Path) -> None:
    _run(tmp_path, "20261211T100000Z-api", citation_precision=0.8, quality_gate_passed=False)
    _run(tmp_path, "20261212T100000Z-api")
    _run(tmp_path, "20261212T110000Z-fake", target="fake")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "summary.json").write_text("{", encoding="utf-8")

    runs = dashboard.load_runs(tmp_path)
    assert [r.name for r in runs] == ["20261211T100000Z-api", "20261212T100000Z-api"]
    assert round(sum(r.spent_usd for r in runs), 2) == 1.28
    assert len(dashboard.load_runs(tmp_path, include_fake=True)) == 3

    assert dashboard.main(["--reports", str(tmp_path)]) == 0
    page = (tmp_path / "dashboard.html").read_text(encoding="utf-8")
    assert "1.280 $" in page  # toplam harcama
    assert page.count("<svg") == len(dashboard.TRENDS)
    assert "<title>20261212T100000Z · %92.0</title>" in page  # nokta tooltip'i
    assert "✗ kaldı" in page and "✓ geçti" in page
    assert "20261212T110000Z" not in page  # sahte koşu yok


def test_dashboard_without_runs(tmp_path: Path) -> None:
    assert dashboard.main(["--reports", str(tmp_path)]) == 0
    assert "Henüz gerçek eval koşusu yok" in (tmp_path / "dashboard.html").read_text(
        encoding="utf-8"
    )


def test_baseline_report(tmp_path: Path) -> None:
    run = _run(tmp_path, "20261214T090000Z-api", fabricated_rate=0.1)
    assert (
        dashboard.main(
            [
                "--reports",
                str(tmp_path),
                "--baseline",
                str(run),
                "--spent-usd",
                "0.71",
                "--note",
                "İlk ölçüm",
            ]
        )
        == 0
    )
    md = (tmp_path / "baseline-20261214.md").read_text(encoding="utf-8")
    assert "| Atıf doğruluğu (citation precision) | %92.0 | >= 0.9 | ✅ |" in md
    assert "| Uydurma kaynak oranı | %10.0 | <= 0 | ❌ |" in md
    assert "Console'da görülen: 0.710 $" in md
    assert "İlk ölçüm" in md and "| q1 | completed |" in md
    assert dashboard.main(["--baseline", str(tmp_path / "yok")]) == 2
