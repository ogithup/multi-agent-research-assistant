from evals.metrics import score_report

REPORT = """# Rapor
## Özet
EdgeFace LFW'de 99.7% doğruluk elde eder [1]. GhostFaceNet 4M parametreye sahiptir.
Her iki model de mobil cihazlarda çalışır [2][3].
## Kaynakça
[1] EdgeFace — https://arxiv.org/abs/2307.01838
[2] GhostFaceNets — https://doi.org/10.1109/ACCESS.2023.3266068
[4] Kullanılmayan kaynak
"""


def test_structural_scores() -> None:
    s = score_report(
        REPORT,
        {
            "required_terms": ["EdgeFace", "IJB-C"],
            "required_sections": ["Özet", "Kaynakça", "Bulgular"],
        },
    )
    assert s.dangling_citations == [3]
    assert s.orphan_references == [4]
    assert round(s.citation_integrity, 2) == 0.67
    assert s.numeric_sentences == 2
    assert s.uncited_numeric_ratio == 0.5
    assert s.missing_terms == ["IJB-C"]
    assert s.missing_sections == ["Bulgular"]
    assert round(s.references_with_link, 2) == 0.67


def test_empty_report() -> None:
    s = score_report("")
    assert s.citation_integrity == 0.0
    assert s.reference_count == 0
