# EdgeFace ve GhostFaceNets test verisi

`edgeface_ghostfacenets.json`, ağ bağlantısı ve API anahtarı olmadan ortak araştırma
senaryosunu çalıştırmak için 20 arama sonucu ve 10 metin kaydı içerir. Soru
`query` alanındadır. Arama sonuçlarının sırası sabittir. Üst sıralardaki
kaynaklar iki model ailesini doğrudan karşılaştırmak için gereken verileri içerir.

- `search_results` öğelerinin alanları `url`, `title` ve `snippet` olup
  doğrudan `web_search.run` için mock yanıt olarak kullanılabilir.
- `documents` öğeleri `url` ile arama sonuçlarına bağlanır. `text` alanı
  `fetch.run` yanıtında kullanılabilir. `content_type` kaynağın biçimini,
  `location` alıntının yerini, `text_kind` kısa alıntıyı veya tablodan
  aktarılan ölçümleri gösterir. Metin kaydı olmayan URL'ler arama yanıtında
  kalır ve kaynak hatası testlerinde kullanılabilir.

`backend` dizininden yükleme örneği

```python
import json
from pathlib import Path
from unittest.mock import AsyncMock

path = Path("tests/fixtures/sources/edgeface_ghostfacenets.json")
scenario = json.loads(path.read_text(encoding="utf-8"))
documents_by_url = {document["url"]: document for document in scenario["documents"]}


async def search(query: str, max_results: int = 8) -> list[dict[str, str]]:
    return scenario["search_results"][:max_results]


web_search_run = AsyncMock(side_effect=search)
fetch_run = AsyncMock(side_effect=lambda url: documents_by_url[url])
```

Rapor testinde LFW ve IJB-C değerlerinin model varyantı ve deneyle birlikte
atıflandığını, IJB-C ölçütünün TAR@FAR=1e-4 olarak korunduğunu kontrol edin.
EFaR tablosu parametre ve FLOPs karşılaştırmasına dayanak sağlar. Mobil gecikme
için iki modeli aynı cihaz ve çalışma koşullarında ölçen bir kayıt gerekir.
Verideki Snapdragon 820 ölçümü MobileFaceNet'e aittir.
