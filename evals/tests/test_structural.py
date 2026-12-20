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


FULL_REPORT = """## Özet
EdgeFace LFW'de 99.7% doğruluk elde eder [1]. GhostFaceNet 4M parametreye sahiptir.
## Yöntem
3 arama sorgusu ile 12 kaynak tarandı, 5 kaynak okundu.
## Bulgular
- EdgeFace-S 306 MFLOPs kullanır. [1]
- GhostFaceNet bilgisi https://arxiv.org/abs/2304.12345 adresinde yer alır [2].
## Erişilemeyen Kaynaklar
- https://example.org/paper-2023 (HTTP 403)
## Sınırlılıklar
- İş başına bütçe 0.25 $ ile sınırlıydı.
## Kaynakça
[1] EdgeFace — https://arxiv.org/abs/2307.01838
[2] GhostFaceNets — https://doi.org/10.1109/ACCESS.2023.3266068
"""


def test_uncited_numeric_counts_only_claim_sections() -> None:
    s = score_report(FULL_REPORT)
    # Sayılan: 99.7% [1], 4M (atıfsız), 306 MFLOPs ". [1]" → önceki cümleye bağlanır.
    # URL rakamları, Yöntem, Erişilemeyen Kaynaklar ve Sınırlılıklar sayılmaz.
    assert s.numeric_sentences == 3
    assert round(s.uncited_numeric_ratio, 2) == 0.33


def test_english_non_claim_sections_are_skipped() -> None:
    md = "## Summary\nX reaches 90% [1].\n## Method\n4 queries, 10 sources.\n## Limitations\n- Budget 0.25 $.\n"
    s = score_report(md)
    assert s.numeric_sentences == 1
    assert s.uncited_numeric_ratio == 0.0
