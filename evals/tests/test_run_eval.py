import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from evals import run_eval
from evals.metrics import LexicalJudge
from evals.metrics.links import make_client
from evals.run_eval import (
    ApiTarget,
    Case,
    EvalOptions,
    FakeTarget,
    apply_overrides,
    evaluate,
    job_budget,
    judge_budget,
    load_cases,
    load_env_files,
    summarize,
)

ROOT = Path(run_eval.__file__).resolve().parent.parent


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for k in ("LLM_MAX_BUDGET_USD", "EVAL_JUDGE_BUDGET_USD", "LLM_PROFILE", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    # main() geliştiricinin .env'ini okumasın (DATABASE_URL vb. diğer testlere sızmasın).
    monkeypatch.setattr(run_eval, "load_env_files", lambda *a, **k: None)
    return monkeypatch


def test_load_sprint1_json_dataset() -> None:
    cases = load_cases(ROOT / "evals/datasets/sprint1_draft.json", None, 3)
    assert len(cases) == 3
    assert cases[0].id == "eval_01"
    assert cases[0].expected["min_sources"] == 5
    assert "LFW" in cases[0].expected["required_terms"]


def test_depth_and_budget_override_every_case(clean_env: pytest.MonkeyPatch) -> None:
    cases = load_cases(ROOT / "evals/fixtures/smoke.jsonl", None, None)
    assert {c.params["depth"] for c in cases} == {"standard", "quick"}
    clean_env.setenv("LLM_MAX_BUDGET_USD", "0.25")
    apply_overrides(cases, "quick", job_budget(None))
    assert {c.params["depth"] for c in cases} == {"quick"}
    assert {c.params["max_budget_usd"] for c in cases} == {0.25}


def test_budget_sources(clean_env: pytest.MonkeyPatch) -> None:
    assert job_budget(None) is None  # API kendi varsayılanını kullanır
    assert job_budget(0.3) == 0.3
    clean_env.setenv("LLM_MAX_BUDGET_USD", "0.25")
    assert job_budget(None) == 0.25
    assert job_budget(0.1) == 0.1  # komut satırı kazanır
    with pytest.raises(SystemExit):
        job_budget(9.0)  # API sınırı 5 $
    assert judge_budget(None) == 0.25
    clean_env.setenv("EVAL_JUDGE_BUDGET_USD", "0.05")
    assert judge_budget(None) == 0.05
    assert judge_budget(0.5) == 0.5


def test_load_env_files_does_not_override(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# yorum\nLLM_PROFILE=haiku\nLLM_MAX_BUDGET_USD=0.25  # iş başına\n"
        "export EVAL_JUDGE_BUDGET_USD='0.05'\nANTHROPIC_API_KEY=\n",
        encoding="utf-8",
    )
    clean_env.setenv("LLM_PROFILE", "default-from-shell")
    load_env_files([env])
    import os

    assert os.environ["LLM_PROFILE"] == "default-from-shell"
    assert os.environ["LLM_MAX_BUDGET_USD"] == "0.25"
    assert os.environ["EVAL_JUDGE_BUDGET_USD"] == "0.05"


class FakeApi:
    """POST /research → 1 yoklama 'running' → 'completed' → rapor."""

    def __init__(self, never_finish: bool = False) -> None:
        self.never_finish = never_finish
        self.posted: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.polls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/v1/research":
            self.posted.append(json.loads(request.content))
            return httpx.Response(202, json={"job_id": "j1", "status": "queued"})
        if request.method == "POST" and path.endswith("/cancel"):
            self.cancelled.append(path)
            return httpx.Response(200, json={"job_id": "j1", "status": "cancelled"})
        if path == "/api/v1/research/j1":
            self.polls += 1
            done = not self.never_finish and self.polls > 1
            return httpx.Response(
                200,
                json={
                    "job_id": "j1",
                    "status": "completed" if done else "running",
                    "report_id": "r1",
                    "cost_usd": 0.12,
                },
            )
        if path == "/api/v1/reports/r1":
            return httpx.Response(
                200,
                json={
                    "id": "r1",
                    "question": "q",
                    "markdown": "## Özet\nQUIC bağlantıyı tek RTT içinde kurar [1]. "
                    "Uydurma kaynağa dayanan bir cümle daha burada [2].\n## Kaynakça\n"
                    "[1] a — https://quic.example/rfc\n[2] b — https://fake.example/none",
                    "sources": [
                        {"n": 1, "title": "a", "url": "https://quic.example/rfc"},
                        {"n": 2, "title": "b", "url": "https://fake.example/none"},
                    ],
                },
            )
        return httpx.Response(404)


def _web(request: httpx.Request) -> httpx.Response:
    if request.url.host == "quic.example":
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            text="QUIC bağlantıyı tek RTT içinde kurar.",
        )
    return httpx.Response(404)


async def test_api_target_end_to_end_with_links_and_judge() -> None:
    api = FakeApi()
    target = ApiTarget(
        "http://api", None, timeout_s=5, poll_s=0, transport=httpx.MockTransport(api)
    )
    case = Case(
        "q1", "QUIC ile TCP'yi karşılaştır", params={"depth": "quick", "max_budget_usd": 0.25}
    )
    opts = EvalOptions(
        check_links=True,
        judge=LexicalJudge(),
        link_client=lambda: make_client(transport=httpx.MockTransport(_web)),
    )
    rows = await evaluate([case], target, 1, opts)
    row = rows[0]
    assert api.posted[0] == {
        "question": "QUIC ile TCP'yi karşılaştır",
        "depth": "quick",
        "max_budget_usd": 0.25,
    }
    assert row["status"] == "completed" and row["cost_usd"] == 0.12
    assert row["depth"] == "quick"
    assert row["citation_recall"] == 1.0
    assert row["links"]["ok"] == 1 and row["links"]["broken"] == 1
    assert row["links"]["broken_urls"] == ["https://fake.example/none"]
    # [2]'nin metni yok (404) → doğrulanamadı; [1] destekleniyor.
    assert row["faithfulness"]["judged_pairs"] == 1
    assert row["faithfulness"]["citation_precision"] == 1.0

    s = summarize(rows)
    assert s["fabricated_rate"] == 0.5
    assert s["quality_gate"]["fabricated_rate"] is False
    assert s["quality_gate_passed"] is False
    assert s["cost_total_usd"] == 0.12


async def test_api_target_timeout_cancels_job() -> None:
    api = FakeApi(never_finish=True)
    target = ApiTarget(
        "http://api", None, timeout_s=0.05, poll_s=0.01, transport=httpx.MockTransport(api)
    )
    res = await target.run(Case("q1", "uzun süren soru"))
    assert res.status == "timeout"
    assert api.cancelled == ["/api/v1/research/j1/cancel"]


def test_summarize_counts_failed_job_cost() -> None:
    rows = [
        {
            "id": "a",
            "status": "completed",
            "duration_s": 10.0,
            "cost_usd": 0.2,
            "scores": None,
            "meets_min_sources": None,
        },
        {
            "id": "b",
            "status": "failed",
            "duration_s": 3.0,
            "cost_usd": 0.05,
            "scores": None,
            "meets_min_sources": None,
        },
    ]
    s = summarize(rows, judge_cost_usd=0.01)
    assert s["success_rate"] == 0.5
    assert s["cost_avg_usd"] == 0.2
    assert s["cost_total_usd"] == 0.25
    assert s["judge_cost_usd"] == 0.01
    assert s["quality_gate"]["success_rate"] is False


def test_main_fake_target_writes_report(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    code = run_eval.main(
        [
            "--target",
            "fake",
            "--limit",
            "2",
            "--depth",
            "quick",
            "--budget",
            "0.25",
            "--out-dir",
            str(tmp_path),
            "--fail-on-gate",
        ]
    )
    assert code == 0
    data = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert data["meta"]["depth"] == "quick" and data["meta"]["job_budget_usd"] == 0.25
    assert data["meta"]["links"] is False and data["meta"]["judge"] == "lexical"
    assert data["summary"]["citation_precision"] == 1.0
    assert data["summary"]["quality_gate_passed"] is True
    rows = [
        json.loads(x) for x in (tmp_path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert {r["depth"] for r in rows} == {"quick"}
    md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "citation_precision" in md and "yaklaşık" in md


def test_main_llm_judge_needs_key(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    assert run_eval.main(["--target", "fake", "--judge", "llm", "--out-dir", str(tmp_path)]) == 2


async def test_fake_target_is_self_consistent() -> None:
    res = await FakeTarget().run(Case("x", "soru", expected={"required_terms": ["QUIC"]}))
    assert res.status == "completed"
    assert all(s.get("content") for s in res.sources)
