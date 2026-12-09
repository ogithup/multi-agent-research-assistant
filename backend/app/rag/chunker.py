"""Split extracted text into overlapping windows with stable source offsets."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

DEFAULT_CHUNK_TOKENS = 800
DEFAULT_OVERLAP_TOKENS = 120

_LEXEMES = re.compile(r"\w+|[^\w\s]")
_BYTES_PER_ESTIMATED_TOKEN = 4


@dataclass(frozen=True, slots=True)
class TextChunk:
    """A verbatim source slice with Python character offsets."""

    text: str
    start: int
    end: int
    token_count: int


def _token_spans(text: str) -> Iterator[tuple[int, int]]:
    # Estimate tokens from Unicode-safe groups within each word or punctuation mark.
    for match in _LEXEMES.finditer(text):
        start = match.start()
        used_bytes = 0
        for index, char in enumerate(match.group(), start=start):
            char_bytes = len(char.encode("utf-8"))
            if used_bytes + char_bytes > _BYTES_PER_ESTIMATED_TOKEN:
                yield start, index
                start = index
                used_bytes = 0
            used_bytes += char_bytes
        yield start, match.end()


def chunk_text(
    text: str,
    *,
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[TextChunk]:
    """Return original text slices with approximately 800 tokens and 15% overlap by default."""
    if chunk_tokens < 1 or not 0 <= overlap_tokens < chunk_tokens:
        raise ValueError("Expected 0 <= overlap_tokens < chunk_tokens")

    spans = list(_token_spans(text))
    chunks: list[TextChunk] = []
    start = 0
    while start < len(spans):
        stop = min(start + chunk_tokens, len(spans))
        text_start, text_end = spans[start][0], spans[stop - 1][1]
        chunks.append(
            TextChunk(
                text=text[text_start:text_end],
                start=text_start,
                end=text_end,
                token_count=stop - start,
            )
        )
        if stop == len(spans):
            break
        start = stop - overlap_tokens
    return chunks
