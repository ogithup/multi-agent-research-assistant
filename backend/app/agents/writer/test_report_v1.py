import pytest
from types import SimpleNamespace

from app.agents.writer.report_v1 import (
    build_citation_map, render_table, run_v1, strip_invalid_citations, TITLES,
)


def make_state():
    analysis = SimpleNamespace(
        findings=[SimpleNamespace(statement="EdgeFace daha küçük", evidence_ids=["e1"], confidence="high")],
        table_rows=[SimpleNamespace(metric="LFW", cells=[
            SimpleNamespace(subject="EdgeFace", value="99.7%", evidence_ids=["e1"]),
            SimpleNamespace(subject="GhostFaceNet", value="99.6%", evidence_ids=["e2"]),
        ])],
        contradictions=[SimpleNamespace(topic="EdgeFace — LFW", note="farklı",
                                        claims=[SimpleNamespace(evidence_id="e1", value="99.7%"),
                                                SimpleNamespace(evidence_id="e2", value="99.4%")])],
        unknowns=["IJB-C bulunamadı"],
    )
    return {
        "question": "EdgeFace vs GhostFaceNet", "params": {"lang": "tr"}, "plan": None,
        "analysis": analysis,
        "evidence": [SimpleNamespace(id="e1", source_id="s1"), SimpleNamespace(id="e2", source_id="s2")],
        "sources": [SimpleNamespace(id="s1", title="EdgeFace paper", url="https://arxiv.org/abs/1", doi=None, accessible=True),
                    SimpleNamespace(id="s2", title="Ghost paper", url=None, doi="10.1/abc", accessible=True),
                    SimpleNamespace(id="s3", title="Closed", url="https://paywall.example", doi=None, accessible=False)],
        "errors": [],
    }


class Ctx:
    def __init__(self):
        self.events = []
        self.llm = self

    async def complete(self, role, system, prompt, **kw):
        return "Özet metni [1] ve uydurma [9]."

    async def emit(self, name, data):
        self.events.append((name, data))


def test_strip_invalid_citations():
    assert strip_invalid_citations("a [1] b [9]", {1}) == "a [1] b "


def test_table_has_citations_and_columns():
    st = make_state()
    cmap = build_citation_map(st)
    md = render_table(st["analysis"].table_rows, cmap, TITLES["tr"])
    assert "| Metrik | EdgeFace | GhostFaceNet |" in md
    assert "99.7% [1]" in md and "99.6% [2]" in md


@pytest.mark.asyncio
async def test_full_report_sections_and_streaming():
    ctx = Ctx()
    res = await run_v1(make_state(), ctx)
    md = res["report"].markdown
    for h in ["## Özet", "## Yöntem", "## Bulgular", "## Karşılaştırma Tablosu",
              "## Bilinmeyenler ve Çelişkiler", "## Erişilemeyen Kaynaklar", "## Sınırlılıklar", "## Kaynakça"]:
        assert h in md
    assert "[9]" not in md                       # uydurma atıf silindi
    assert "https://paywall.example" in md       # erişilemeyen kaynak listelendi
    assert "https://doi.org/10.1/abc" in md      # DOI linki üretildi
    assert [n for n, _ in ctx.events] == ["report_delta"] * 9
    assert res["report"].inaccessible_sources == ["https://paywall.example"]
    assert [c.n for c in res["report"].citations] == [1, 2]
    assert res["report"].partial is False
    assert ctx.events[0][1]["markdown"].startswith("# EdgeFace")
