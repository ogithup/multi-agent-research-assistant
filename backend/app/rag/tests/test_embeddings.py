import json

import httpx
import pytest
import respx

from app.rag.embeddings import BGE_M3_DIMENSIONS, EmbeddingError, OllamaEmbeddingProvider

_ENDPOINT = "http://127.0.0.1:11434/api/embed"


@respx.mock
async def test_ollama_batches_and_preserves_order() -> None:
    texts = [f"Metin {i}" for i in range(18)]

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "bge-m3" and body["truncate"] is False
        return httpx.Response(
            200,
            json={
                "embeddings": [
                    [float(text.split()[-1]) + 1.0] + [0.0] * (BGE_M3_DIMENSIONS - 1)
                    for text in body["input"]
                ]
            },
        )

    route = respx.post(_ENDPOINT).mock(side_effect=respond)
    vectors = await OllamaEmbeddingProvider().embed(texts)

    assert route.call_count == 2
    assert [vector[0] for vector in vectors] == list(range(1, 19))
    assert all(len(vector) == BGE_M3_DIMENSIONS for vector in vectors)


@pytest.mark.parametrize("vectors", [[], [[1.0]], [[0.0] * BGE_M3_DIMENSIONS]])
@respx.mock
async def test_ollama_rejects_missing_or_unusable_vectors(vectors: list[list[float]]) -> None:
    respx.post(_ENDPOINT).respond(json={"embeddings": vectors})
    with pytest.raises(EmbeddingError, match="invalid embedding"):
        await OllamaEmbeddingProvider().embed(["EdgeFace"])


@respx.mock
async def test_ollama_provider_failure_has_a_safe_error() -> None:
    respx.post(_ENDPOINT).respond(503, json={"error": "private document data"})
    with pytest.raises(EmbeddingError, match="Ollama returned HTTP 503") as caught:
        await OllamaEmbeddingProvider().embed(["EdgeFace"])
    assert "private document data" not in str(caught.value)


async def test_empty_and_blank_embeddings_do_not_require_provider() -> None:
    provider = OllamaEmbeddingProvider()
    assert await provider.embed([]) == []
    with pytest.raises(ValueError, match="blank"):
        await provider.embed(["good", "  "])
