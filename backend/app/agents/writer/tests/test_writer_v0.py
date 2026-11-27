import asyncio
from dataclasses import dataclass
from backend.app.agents.writer.agent import WriterAgent


@dataclass
class _FakeResponse:
    content: str


class _FakeLLM:
    async def complete(self, role: str, system: str, prompt: str) -> _FakeResponse:
        return _FakeResponse(
            content="# Araştırma Raporu\n\n## Özet\nTest özeti [1].\n\n## Kaynakça\n- [1] Test"
        )


class _FakeContext:
    llm = _FakeLLM()


def test_writer_v0_generates_structured_markdown_without_llm() -> None:
    agent = WriterAgent()
    state = {
        "question": "EdgeFace vs GhostFaceNet",
        "sources": [
            {"title": "EdgeFace Paper", "url": "https://arxiv.org/abs/2307.01838"},
            {"title": "GhostFaceNets Paper", "url": "https://arxiv.org/abs/2304.06024"},
        ],
        "analysis": {
            "summary": "EdgeFace daha düşük FLOPs sunar [1], GhostFaceNet yüksek doğruluk sağlar [2].",
            "findings": "| Model | LFW |\n|---|---|\n| EdgeFace | %99.73 [1] |\n| GhostFaceNet | %99.83 [2] |",
            "limitations": "Farklı mobil işlemcilerde ölçülmüştür.",
        },
    }

    result = asyncio.run(agent.run(state))
    report = result["report"]

    assert "## Özet" in report["markdown"]
    assert "## Bulgular ve Karşılaştırma" in report["markdown"]
    assert "## Sınırlılıklar ve Çelişkiler" in report["markdown"]
    assert "## Kaynakça" in report["markdown"]
    assert "[1] EdgeFace Paper" in report["markdown"]
    assert "[2] GhostFaceNets Paper" in report["markdown"]


def test_writer_v0_with_fake_llm_context() -> None:
    agent = WriterAgent()
    state = {
        "question": "EdgeFace vs GhostFaceNet",
        "sources": [{"title": "EdgeFace Paper", "url": "https://arxiv.org/abs/2307.01838"}],
    }

    result = asyncio.run(agent.run(state, ctx=_FakeContext()))
    assert "Test özeti [1]." in result["report"]["markdown"]
