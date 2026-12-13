import json
from typing import Any

from app.llm import LLMGateway
from app.llm.gateway import ProviderResponse
from evals.metrics import LexicalJudge, LLMJudge, extract_claims, score_faithfulness
from evals.metrics.faithfulness import best_passages

REPORT = """## Bulgular
EdgeFace LFW üzerinde 99.83% doğruluk elde eder [1].
GhostFaceNet IJB-C üzerinde 96.5% TAR değerine ulaşır [2].
EdgeFace modeli yalnızca 1.77M parametre içerir ve mobilde çalışır [1][2].
Bu cümlenin kaynağı açılamadı ama yine de atıf taşıyor [3].
Atıfsız bir cümle sadakat ölçümüne girmez burada.
## Kaynakça
[1] a
[2] b
[3] c
"""

SOURCES = {
    1: "EdgeFace is efficient. " * 200
    + "On LFW, EdgeFace achieves 99.83% accuracy with only 1.77M parameters. "
    + "The EdgeFace model runs in real time on mobile devices and LFW doğruluk 99.83% olarak raporlanır, "
    + "EdgeFace modeli 1.77M parametre içerir mobilde çalışır.",
    2: "GhostFaceNet IJB-C sonuçları: TAR 95.1% (FAR=1e-4).",
    3: "",
}


def test_best_passages_finds_the_relevant_window() -> None:
    passages = best_passages("EdgeFace LFW 99.83% doğruluk", SOURCES[1], k=1)
    assert "99.83" in passages[0]
    assert best_passages("x", "") == []


async def test_lexical_judge_scores_pairs() -> None:
    claims = extract_claims(REPORT)
    s = await score_faithfulness(claims, SOURCES, LexicalJudge())
    assert s.judge == "lexical"
    assert s.cited_claims == 4
    assert s.pairs == 5  # [1], [2], [1][2], [3]
    assert s.judged_pairs == 4  # [3]'ün metni yok → doğrulanamadı
    assert s.verifiable_ratio == 0.8
    # 99.83 kaynakta var → desteklenir; 96.5 kaynakta yok → desteklenmez.
    assert s.supported_pairs == 2
    assert s.citation_precision == 0.5
    assert any(u["n"] == 2 and "96.5" in u["reason"] for u in s.unsupported)
    # İddia başına en iyi puan: 5, ≤2, 5 → faithfulness
    assert s.faithfulness_avg is not None and 3.0 <= s.faithfulness_avg < 4.5


async def test_no_citations_means_no_score() -> None:
    s = await score_faithfulness(
        extract_claims("Atıfsız uzun bir cümle burada duruyor."), {}, LexicalJudge()
    )
    assert s.cited_claims == 0 and s.citation_precision is None and s.faithfulness_avg is None


async def test_max_claims_samples_evenly() -> None:
    md = "\n".join(f"İddia numarası {i} burada yer alıyor [1]." for i in range(40))
    s = await score_faithfulness(
        extract_claims(md), {1: "İddia numarası burada yer alıyor"}, LexicalJudge(), max_claims=10
    )
    assert s.cited_claims == 10


class ScriptedProvider:
    """Gerçek sağlayıcı yerine: 'IJB-C' geçen iddiaya 2, diğerlerine 5 puan verir."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate(self, **kw: Any) -> ProviderResponse:
        self.calls.append(kw)
        score = 2 if "IJB-C" in kw["prompt"].split("PASSAGES:")[0] else 5
        return ProviderResponse(
            text=json.dumps({"score": score, "reason": "test"}), input_tokens=1000, output_tokens=50
        )


def _gateway(provider: ScriptedProvider, budget: float) -> LLMGateway:
    config = {"roles": {"judge": {"model": "claude-haiku-5-5"}}, "retry": {"max_attempts": 1}}
    return LLMGateway(provider, config=config, budget_usd=budget)


async def test_llm_judge_uses_gateway_and_tracks_cost() -> None:
    provider = ScriptedProvider()
    judge = LLMJudge(_gateway(provider, budget=1.0))
    s = await score_faithfulness(extract_claims(REPORT), SOURCES, judge)
    assert s.judge == "llm"
    assert len(provider.calls) == 4
    assert provider.calls[0]["model"] == "claude-haiku-5-5"
    assert "PASSAGES" in provider.calls[0]["prompt"] and "data" in provider.calls[0]["system"]
    assert s.supported_pairs == 3 and s.citation_precision == 0.75
    assert judge.cost_usd > 0


async def test_llm_judge_stops_when_budget_is_spent() -> None:
    provider = ScriptedProvider()
    # Bir çağrı ≈ 0.00125 $: ikinci çağrıdan sonra bütçe biter, kalanlar yargılanmaz.
    judge = LLMJudge(_gateway(provider, budget=0.002))
    s = await score_faithfulness(extract_claims(REPORT), SOURCES, judge)
    assert s.budget_exhausted
    assert len(provider.calls) == 2
    assert s.judged_pairs == 2
    assert judge.cost_usd <= 0.002 + 0.00125
