"""Embedding provider contract and local BGE-M3 implementation."""

from collections.abc import Sequence
from typing import Protocol

import httpx
from pydantic import BaseModel, FiniteFloat, ValidationError

BGE_M3_DIMENSIONS = 1024
_MAX_BATCH_SIZE = 16
_MODEL = "bge-m3"


class EmbeddingError(RuntimeError):
    """The configured provider could not produce usable embeddings."""


class EmbeddingProvider(Protocol):
    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per input in the original order."""
        ...


class _OllamaResponse(BaseModel):
    embeddings: list[list[FiniteFloat]]


class OllamaEmbeddingProvider:
    """Use a separately running Ollama service for BGE-M3 embeddings."""

    dimensions = BGE_M3_DIMENSIONS

    def __init__(self, base_url: str = "http://127.0.0.1:11434") -> None:
        self._url = f"{base_url.rstrip('/')}/api/embed"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not text.strip() for text in texts):
            raise ValueError("Embedding inputs must not be blank")

        vectors: list[list[float]] = []
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=5.0),
                trust_env=False,
            ) as client:
                for start in range(0, len(texts), _MAX_BATCH_SIZE):
                    batch = list(texts[start : start + _MAX_BATCH_SIZE])
                    response = await client.post(
                        self._url,
                        json={"model": _MODEL, "input": batch, "truncate": False},
                    )
                    response.raise_for_status()
                    parsed = _OllamaResponse.model_validate_json(response.content)
                    if len(parsed.embeddings) != len(batch) or any(
                        len(vector) != self.dimensions or not any(vector)
                        for vector in parsed.embeddings
                    ):
                        raise EmbeddingError("Ollama returned an invalid embedding shape or vector")
                    vectors.extend(parsed.embeddings)
        except httpx.HTTPStatusError as exc:
            raise EmbeddingError(f"Ollama returned HTTP {exc.response.status_code}") from None
        except httpx.RequestError:
            raise EmbeddingError("Ollama embedding request failed") from None
        except ValidationError:
            raise EmbeddingError("Ollama returned an invalid embedding response") from None
        return vectors
