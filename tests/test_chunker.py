import pytest

from app.services.chunker import chunk_text


def test_chunk_text_empty_and_whitespace():
    assert chunk_text("") == []
    assert chunk_text("   \n\t  ") == []


def test_chunk_text_shorter_than_window():
    text = "Hola mundo esto es una prueba corta de chunking."
    chunks = chunk_text(text, chunk_size_words=200, overlap_words=40)
    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].word_count == 9
    assert chunks[0].content == text


def test_chunk_text_overlapping_windows():
    words = [f"word{i}" for i in range(450)]
    text = " ".join(words)
    chunks = chunk_text(text, chunk_size_words=200, overlap_words=40)

    # Step = 160 -> starts at 0, 160, 320 -> 3 chunks
    assert len(chunks) == 3
    assert chunks[0].word_count == 200
    assert chunks[1].word_count == 200
    assert chunks[2].word_count == 130
    assert [c.chunk_index for c in chunks] == [0, 1, 2]

    # Verify exact 40-word overlap between chunk 0 and chunk 1
    c0_words = chunks[0].content.split()
    c1_words = chunks[1].content.split()
    assert c0_words[-40:] == c1_words[:40]


def test_chunk_text_invalid_params():
    with pytest.raises(ValueError):
        chunk_text("hola mundo", chunk_size_words=0, overlap_words=0)
    with pytest.raises(ValueError):
        chunk_text("hola mundo", chunk_size_words=50, overlap_words=50)
    with pytest.raises(ValueError):
        chunk_text("hola mundo", chunk_size_words=50, overlap_words=-1)
