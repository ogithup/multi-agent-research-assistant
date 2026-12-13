from __future__ import annotations

from app.agents.writer.citations import (
    broken_sources,
    check_evidence_quotes,
    normalize_text,
    quote_in_source,
    remove_citations,
    unsupported_citation_numbers,
)
from app.orchestrator.contracts import Citation, Evidence, Source

CONTENT = (
    "EdgeFace is a family of efficient face recognition models. "
    "The EdgeFace-S model reaches 99.73% accuracy on LFW with 3.65 million parameters."
)


def _ev(i: str, source_id: str, quote: str) -> Evidence:
    return Evidence(id=i, source_id=source_id, sub_question_id="q1", quote=quote)


def test_normalize_ignores_case_space_and_curly_quotes() -> None:
    assert normalize_text("  Hello\n “World” ") == 'hello "world"'


def test_exact_quote_is_found() -> None:
    assert quote_in_source("reaches 99.73% accuracy on LFW", CONTENT)


def test_quote_with_different_case_and_spacing_is_found() -> None:
    assert quote_in_source("REACHES   99.73%\naccuracy on lfw", CONTENT)


def test_quote_with_one_changed_word_is_found_fuzzily() -> None:
    assert quote_in_source(
        "The EdgeFace-S model achieves 99.73% accuracy on LFW with 3.65 million parameters.",
        CONTENT,
    )


def test_invented_quote_is_not_found() -> None:
    assert not quote_in_source("GhostFaceNet reaches 99.40% accuracy on IJB-C benchmark", CONTENT)


def test_short_quote_needs_exact_match() -> None:
    assert quote_in_source("99.73%", CONTENT)
    assert not quote_in_source("98.00%", CONTENT)


def test_empty_quote_or_content_is_not_found() -> None:
    assert not quote_in_source("", CONTENT)
    assert not quote_in_source("anything", "")


def test_check_evidence_quotes_statuses() -> None:
    sources = [
        Source(id="s1", url="https://a.example", title="A", content=CONTENT),
        Source(id="s2", url="https://b.example", title="B", content=""),
    ]
    evidence = [
        _ev("e1", "s1", "reaches 99.73% accuracy on LFW"),
        _ev("e2", "s1", "completely made up sentence about nothing"),
        _ev("e3", "s2", "no text to compare with"),
        _ev("e4", "s9", "unknown source"),
    ]
    statuses = {c.evidence_id: c.status for c in check_evidence_quotes(evidence, sources)}
    assert statuses == {
        "e1": "ok",
        "e2": "missing",
        "e3": "unverifiable",
        "e4": "unverifiable",
    }


def test_broken_sources_lists_inaccessible_and_bad_links() -> None:
    sources = [
        Source(id="s1", url="https://ok.example", title="ok"),
        Source(id="s2", url="https://closed.example", title="closed", accessible=False),
        Source(id="s3", url="not a link", title="bad"),
    ]
    assert [s.id for s in broken_sources(sources)] == ["s2", "s3"]


def test_unsupported_citation_numbers_can_be_removed_from_text() -> None:
    sources = [Source(id="s1", url="https://a.example", title="A", content=CONTENT)]
    evidence = [_ev("e1", "s1", "reaches 99.73% accuracy on LFW"), _ev("e2", "s1", "made up text")]
    citations = [
        Citation(n=1, source_id="s1", evidence_id="e1"),
        Citation(n=2, source_id="s1", evidence_id="e2"),
    ]
    bad = unsupported_citation_numbers(citations, evidence, sources)
    assert bad == [2]
    assert remove_citations("a [1] b [2]", bad) == "a [1] b "
