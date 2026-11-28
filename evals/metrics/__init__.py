"""Eval metrikleri. S1: yapısal (LLM gerektirmez). S3: citation precision/recall,
link geçerliliği, faithfulness (LLM-as-judge) bu pakete eklenecek."""

from evals.metrics.structural import StructuralScores, score_report

__all__ = ["StructuralScores", "score_report"]
