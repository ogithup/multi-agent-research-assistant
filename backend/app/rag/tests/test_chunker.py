from itertools import pairwise

import pytest

from app.rag.chunker import chunk_text


def test_default_chunks_preserve_source_spans_and_overlap() -> None:
    text = " ".join(["test"] * 1500)
    chunks = chunk_text(text)

    assert [chunk.token_count for chunk in chunks] == [800, 800, 140]
    assert chunks[0].start == 0
    assert chunks[-1].end == len(text)
    assert all(chunk.text == text[chunk.start : chunk.end] for chunk in chunks)
    assert text[chunks[1].start : chunks[0].end] == " ".join(["test"] * 120)


def test_chunk_offsets_keep_multilingual_text_verbatim() -> None:
    text = "  İğne e\u0301 中文 🙂\nikinci satır  "
    chunks = chunk_text(text, chunk_tokens=4, overlap_tokens=1)

    assert {char for chunk in chunks for char in chunk.text if not char.isspace()} == {
        char for char in text if not char.isspace()
    }
    assert all(chunk.text == text[chunk.start : chunk.end] for chunk in chunks)
    assert all(first.start < second.start for first, second in pairwise(chunks))


def test_chunker_skips_blank_text_and_does_not_repeat_single_window() -> None:
    assert chunk_text(" \t\n") == []
    (chunk,) = chunk_text("one two four", chunk_tokens=3, overlap_tokens=2)
    assert chunk.text == "one two four"


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (3, -1), (3, 3)])
def test_rejects_invalid_windows(size: int, overlap: int) -> None:
    with pytest.raises(ValueError, match="overlap_tokens"):
        chunk_text("text", chunk_tokens=size, overlap_tokens=overlap)
