import re
from dataclasses import dataclass
from typing import List

from app.config import settings


@dataclass(frozen=True)
class ChunkData:
    chunk_index: int
    content: str
    word_count: int
    char_start: int
    char_end: int


def chunk_text(
    text: str,
    chunk_size_words: int | None = None,
    overlap_words: int | None = None,
) -> List[ChunkData]:
    """
    Part 1 declared chunking strategy: Overlapping Word Windows.

    Default configuration: 200 words per chunk with 40-word overlap (20% overlap).
    Preserves character offsets against the normalized text and guarantees
    deterministic, non-empty chunks for downstream multi-model embedding.
    """
    size = chunk_size_words if chunk_size_words is not None else settings.CHUNK_SIZE_WORDS
    overlap = overlap_words if overlap_words is not None else settings.CHUNK_OVERLAP_WORDS

    if size <= 0:
        raise ValueError("chunk_size_words must be greater than 0")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap_words must satisfy 0 <= overlap_words < chunk_size_words")

    normalized = re.sub(r"[ \t]+", " ", (text or "").strip())
    if not normalized:
        return []

    word_matches = list(re.finditer(r"\S+", normalized))
    total_words = len(word_matches)
    if total_words == 0:
        return []

    step = size - overlap
    chunks: List[ChunkData] = []
    chunk_index = 0
    start_idx = 0

    while start_idx < total_words:
        end_idx = min(start_idx + size, total_words)
        char_start = word_matches[start_idx].start()
        char_end = word_matches[end_idx - 1].end()
        content = normalized[char_start:char_end].strip()

        chunks.append(
            ChunkData(
                chunk_index=chunk_index,
                content=content,
                word_count=end_idx - start_idx,
                char_start=char_start,
                char_end=char_end,
            )
        )
        chunk_index += 1

        if end_idx >= total_words:
            break
        start_idx += step

    return chunks
