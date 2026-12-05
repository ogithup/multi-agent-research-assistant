import pytest
from types import SimpleNamespace

from app.agents.analyst.agent import AnalystAgent, find_conflicts, select_evidence, validate_output
from app.agents.analyst.schemas import AnalystOutput, Finding, TableCell, TableRow


def ev(i, score=0.9, src="s1", quote="x"):
    return SimpleNamespace(id=i, source_id=src, quote=quote, page=1, score=score)


def test_weak_evidence_is_dropped_and_sorted():
    items = select_evidence([ev("e1", 0.1), ev("e2", 0.5), ev("e3", 0.9)])
    assert [e.id for e in items] == ["e3", "e2"]


def test_invented_evidence_ids_are_removed():
    out = AnalystOutput(
        findings=[Finding(statement="ok", evidence_ids=["e1", "FAKE"]),
                  Finding(statement="only fake", evidence_ids=["FAKE"])],
        table_rows=[TableRow(metric="LFW", cells=[TableCell(subject="A", value="99%", evidence_ids=["FAKE"])])],
    )
    out, dropped = validate_output(out, {"e1"})
    assert [f.statement for f in out.findings] == ["ok"]
    assert out.table_rows[0].cells[0].value == "—"
    assert dropped >= 3


def test_conflict_detected_when_values_differ():
    out = AnalystOutput(table_rows=[TableRow(metric="LFW", cells=[
        TableCell(subject="EdgeFace", value="99.73%", evidence_ids=["e1"]),
        TableCell(subject="EdgeFace", value="99.40%", evidence_ids=["e2"]),
    ])])
    found = find_conflicts(out)
    assert len(found) == 1 and "EdgeFace" in found[0].topic


class FakeLLM:
    def __init__(self, result):
        self.result = result

    async def complete(self, **kwargs):
        return self.result


@pytest.mark.asyncio
async def test_run_without_evidence_skips_llm():
    ctx = SimpleNamespace(llm=FakeLLM(None))
    res = await AnalystAgent().run({"evidence": [], "question": "q"}, ctx)
    assert res["analysis"].unknowns


@pytest.mark.asyncio
async def test_run_happy_path():
    llm_out = AnalystOutput(
        findings=[Finding(statement="EdgeFace is small", evidence_ids=["e1"])],
        table_rows=[TableRow(metric="LFW", cells=[TableCell(subject="EdgeFace", value="99%", evidence_ids=["e1"])])],
    )
    ctx = SimpleNamespace(llm=FakeLLM(llm_out))
    state = {"evidence": [ev("e1")], "question": "q", "params": {"lang": "tr"}, "plan": None}
    res = await AnalystAgent().run(state, ctx)
    assert len(res["analysis"].findings) == 1


@pytest.mark.asyncio
async def test_llm_failure_does_not_crash():
    class Boom:
        async def complete(self, **kw):
            raise RuntimeError("down")
    res = await AnalystAgent().run(
        {"evidence": [ev("e1")], "question": "q", "params": {}, "plan": None}, SimpleNamespace(llm=Boom()))
    assert "LLM" in res["analysis"].unknowns[0]
