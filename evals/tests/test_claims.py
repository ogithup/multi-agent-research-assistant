from evals.metrics import citation_recall, extract_claims

REPORT = """# Rapor
## Özet
EdgeFace LFW üzerinde 99.83% doğruluk elde eder [1]. GhostFaceNet yaklaşık 4M parametreye sahiptir.
Her iki model de mobil cihazlarda gerçek zamanlı çalışabilir [2][3]. Kısa.

- Liste maddesi olan bir iddia burada yer alıyor [2]
- vs. TCP gibi kısaltmalar cümleyi bölmemeli ve atıf korunmalı [1].

| Model | Params | LFW |
|---|---|---|
| EdgeFace | 1.77M | 99.73 [1] |
| GhostFaceNet | 4.1M | 99.7 |

## Kaynakça
[1] EdgeFace — https://arxiv.org/abs/2307.01838
[2] GhostFaceNets — https://doi.org/10.1109/ACCESS.2023.3266068
"""


def test_extract_claims_sentences_lists_and_tables() -> None:
    claims = extract_claims(REPORT)
    texts = [c.text for c in claims]
    assert texts[0] == "EdgeFace LFW üzerinde 99.83% doğruluk elde eder."
    assert claims[0].citations == [1]
    assert claims[1].citations == []  # atıfsız iddia
    assert claims[2].citations == [2, 3]
    assert "Kısa." not in texts  # 4 kelimeden kısa
    assert claims[3].text.startswith("Liste maddesi") and claims[3].citations == [2]
    assert claims[4].text.startswith("vs. TCP") and claims[4].citations == [1]
    # Tablo: başlık ve ayraç satırı iddia değil, veri satırları iddia.
    assert [c.text for c in claims[5:]] == [
        "EdgeFace | 1.77M | 99.73",
        "GhostFaceNet | 4.1M | 99.7",
    ]
    assert claims[5].citations == [1] and claims[6].citations == []
    assert all("Kaynakça" not in t and "arxiv" not in t for t in texts)


def test_citation_recall() -> None:
    claims = extract_claims(REPORT)
    assert citation_recall(claims) == 5 / 7
    assert citation_recall([]) is None


def test_citation_after_period_belongs_to_previous_sentence() -> None:
    claims = extract_claims(
        "## Özet\nQUIC bağlantıyı tek turda kurar. [4] Sonraki cümle atıfsız kalır burada."
    )
    assert claims[0].citations == [4]
    assert claims[1].citations == []
