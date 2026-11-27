from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar


@dataclass
class ReportSection:
    title: str
    content: str


@dataclass
class DraftReport:
    title: str
    summary: str
    findings_markdown: str
    limitations_markdown: str
    references: list[str] = field(default_factory=list)
    full_markdown: str = ""


class WriterAgent:
    """Sprint 1 Writer v0: Yapılandırılmış şablona göre atıflı Markdown rapor üretir."""

    name: ClassVar[str] = "writer"

    def __init__(self) -> None:
        prompt_path = Path(__file__).parent / "prompts" / "system.md"
        self.system_prompt = (
            prompt_path.read_text(encoding="utf-8")
            if prompt_path.exists()
            else "Sen doğrulanmış kaynaklarla atıflı Markdown rapor yazan Writer ajanısın."
        )

    def _format_references(self, sources: list[dict[str, Any]]) -> list[str]:
        refs: list[str] = []
        for idx, src in enumerate(sources, start=1):
            title = src.get("title") or f"Kaynak {idx}"
            url = src.get("url") or src.get("doi") or "URL belirtilmemiş"
            refs.append(f"- [{idx}] {title} — {url}")
        return refs

    def _build_markdown(
        self,
        question: str,
        summary: str,
        findings: str,
        limitations: str,
        references: list[str],
    ) -> str:
        refs_block = "\n".join(references) if references else "- Kaynak bulunamadı."
        return (
            f"# Araştırma Raporu: {question}\n\n"
            f"## Özet\n{summary}\n\n"
            f"## Bulgular ve Karşılaştırma\n{findings}\n\n"
            f"## Sınırlılıklar ve Çelişkiler\n{limitations}\n\n"
            f"## Kaynakça\n{refs_block}\n"
        )

    async def run(self, state: dict[str, Any], ctx: Any = None) -> dict[str, Any]:
        question: str = state.get("question", "Genel Araştırma Sorusu")
        sources: list[dict[str, Any]] = state.get("sources", [])
        analysis: dict[str, Any] = state.get("analysis") or {}

        references = self._format_references(sources)

        if ctx is not None and getattr(ctx, "llm", None) is not None:
            prompt = (
                f"Soru: {question}\n"
                f"Analiz: {analysis}\n"
                f"Kaynaklar:\n" + "\n".join(references)
            )
            llm_response = await ctx.llm.complete(
                role="writer",
                system=self.system_prompt,
                prompt=prompt,
            )
            markdown_text = getattr(llm_response, "content", str(llm_response))
            return {
                "report": {
                    "title": question,
                    "markdown": markdown_text,
                    "references": references,
                }
            }

        # FakeLLM / offline fallback şablon üretimi
        summary = analysis.get(
            "summary",
            f"'{question}' sorusu için {len(sources)} adet kaynak incelenerek temel bulgular derlenmiştir [1]."
            if sources
            else f"'{question}' sorusu için henüz doğrulanmış kaynak bulunamamıştır.",
        )
        findings = analysis.get(
            "findings",
            "| Kriter | Bulgu | Kaynak |\n|---|---|---|\n| Genel Değerlendirme | İlk tarama tamamlandı | [1] |"
            if sources
            else "Kanıt bulunamadığı için karşılaştırma tablosu oluşturulamadı.",
        )
        limitations = analysis.get(
            "limitations",
            "Bu rapor Sprint 1 tek-ajan MVP sürümü kapsamında otomatik olarak oluşturulmuştur.",
        )

        full_markdown = self._build_markdown(
            question=question,
            summary=summary,
            findings=findings,
            limitations=limitations,
            references=references,
        )

        return {
            "report": {
                "title": question,
                "markdown": full_markdown,
                "references": references,
            }
        }
