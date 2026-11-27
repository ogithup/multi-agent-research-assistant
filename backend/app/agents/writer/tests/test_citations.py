from app.agents.writer.citations import (
    build_bibliography,
    extract_citation_indices,
    is_valid_source_link,
    map_citations_to_sources,
    remove_citations,
)
from app.orchestrator.contracts import Source


def test_extract_citation_indices_preserves_order_and_dedupes() -> None:
    text = "EdgeFace [1], GhostFaceNet [2, 3] ve tekrar [1] ile [4]."
    assert extract_citation_indices(text) == [1, 2, 3, 4]


def test_is_valid_source_link() -> None:
    assert is_valid_source_link("https://arxiv.org/abs/2307.01838")
    assert is_valid_source_link("10.1109/IJCB57857.2023.10448765")
    for bad in ("not-a-url", "10./", "", None):
        assert not is_valid_source_link(bad)


def test_map_citations_and_build_bibliography() -> None:
    sources = [
        Source(id="s1", title="EdgeFace", url="https://arxiv.org/abs/2307.01838"),
        Source(id="s2", title="Broken Source", url="invalid-link"),
    ]
    text = "Ilk bulgu [1], hatali kaynak [2], var olmayan atif [5]."

    matched, invalid = map_citations_to_sources(text, sources)

    assert [m.index for m in matched] == [1]
    assert invalid == [2, 5]
    assert "- [1] EdgeFace — https://arxiv.org/abs/2307.01838" in build_bibliography(matched)
    assert remove_citations("a [1, 5] b [2]", invalid) == "a [1] b "
