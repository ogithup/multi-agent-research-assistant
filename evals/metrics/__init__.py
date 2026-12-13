"""Eval metrikleri.

- structural:   atıf bütünlüğü, atıfsız sayılar, terim/başlık kapsamı (LLM'siz)
- claims:       iddia çıkarımı, citation_recall
- links:        link geçerliliği, uydurma kaynak oranı (NFR-08)
- faithfulness: citation_precision (NFR-07) ve faithfulness 1–5 (lexical ya da LLM-as-judge)
"""

from evals.metrics.claims import Claim, citation_recall, extract_claims
from evals.metrics.faithfulness import (
    FaithfulnessScores,
    LexicalJudge,
    LLMJudge,
    score_faithfulness,
)
from evals.metrics.links import LinkResult, LinkScores, check_links, score_links, source_url
from evals.metrics.structural import StructuralScores, score_report

__all__ = [
    "Claim",
    "FaithfulnessScores",
    "LLMJudge",
    "LexicalJudge",
    "LinkResult",
    "LinkScores",
    "StructuralScores",
    "check_links",
    "citation_recall",
    "extract_claims",
    "score_faithfulness",
    "score_links",
    "score_report",
    "source_url",
]
