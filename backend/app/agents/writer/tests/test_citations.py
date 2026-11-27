from backend.app.agents.writer.citations import (
    build_bibliography,
    extract_citation_indices,
    is_valid_source_link,
    map_citations_to_sources,
)


def test_extract_citation_indices_preserves_order_and_dedupes() -> None:
    text = "EdgeFace %99.73 [1], GhostFaceNet %99.83 [2] ve tekrar [1] ile [3]."
    assert extract_citation_indices(text) == [1, 2, 3]


def test_is_valid_source_link() -> None:
    assert is_valid_source_link("https://arxiv.org/abs/2307.01838") is True
    assert is_valid_source_link("10.1109/IJCB57857.2023.10448765") is True
    assert is_valid_source_link("not-a-url") is False
    assert is_valid_source_link("") is False
    assert is_valid_source_link(None) is False


def test_map_citations_and_build_bibliography() -> None:
    sources = [
        {"id": "s1", "title": "EdgeFace", "url": "https://arxiv.org/abs/2307.01838"},
        {"id": "s2", "title": "Broken Source", "url": "invalid-link"},
    ]
    text = "Ilk bulgu [1], hatali kaynak [2], var olmayan atif [5]."

    matched, invalid = map_citations_to_sources(text, sources)
    assert len(matched) == 1
    assert matched[0].index == 1
    assert invalid == [2, 5]

    bib = build_bibliography(matched)
    assert "## Kaynakça" in bib
    assert "- [1] EdgeFace — https://arxiv.org/abs/2307.01838" in bib
