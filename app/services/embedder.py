import enum
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Literal, Sequence, Tuple

from app.config import settings


class EmbeddingModelKey(str, enum.Enum):
    U2T02 = "u2t02"
    SYMMETRIC = "symmetric"
    E5 = "e5"


class E5Mode(str, enum.Enum):
    """
    Prefix configuration for intfloat/multilingual-e5-base (Part 4):
    - CORRECT: "passage: " for stored chunks, "query: " for user queries.
    - NO_PREFIX: wrong configuration for benchmark (omits prefixes).
    - SWAPPED: wrong configuration for benchmark ("query: " on chunks, "passage: " on queries).
    """

    CORRECT = "correct"
    NO_PREFIX = "no_prefix"
    SWAPPED = "swapped"


@dataclass(frozen=True)
class ModelSpec:
    key: EmbeddingModelKey
    repo_id: str
    dimension: int
    column_name: str
    is_asymmetric: bool
    description: str


MODEL_SPECS: Dict[EmbeddingModelKey, ModelSpec] = {
    EmbeddingModelKey.U2T02: ModelSpec(
        key=EmbeddingModelKey.U2T02,
        repo_id=settings.MODEL_U2T02_ID,
        dimension=768,
        column_name="emb_u2t02",
        is_asymmetric=False,
        description="U2T02 Unsupervised SimCSE winner (BERT-base, CLS pooling, 768d, English SNLI).",
    ),
    EmbeddingModelKey.SYMMETRIC: ModelSpec(
        key=EmbeddingModelKey.SYMMETRIC,
        repo_id=settings.MODEL_SYMMETRIC_ID,
        dimension=384,
        column_name="emb_symmetric",
        is_asymmetric=False,
        description="Symmetric pretrained sentence-transformers model (384d).",
    ),
    EmbeddingModelKey.E5: ModelSpec(
        key=EmbeddingModelKey.E5,
        repo_id=settings.MODEL_E5_ID,
        dimension=768,
        column_name="emb_e5",
        is_asymmetric=True,
        description="Asymmetric multilingual E5 model (768d, requires query:/passage: prefixes).",
    ),
}


def format_text_for_model(
    text: str,
    model_key: EmbeddingModelKey,
    role: Literal["passage", "query"],
    e5_mode: E5Mode = E5Mode.CORRECT,
) -> str:
    """Apply model-specific prefixes (only E5 is asymmetric)."""
    cleaned = (text or "").strip()
    if model_key != EmbeddingModelKey.E5:
        return cleaned

    if e5_mode == E5Mode.NO_PREFIX:
        return cleaned
    if e5_mode == E5Mode.SWAPPED:
        prefix = "query: " if role == "passage" else "passage: "
        return f"{prefix}{cleaned}"

    # Default: E5Mode.CORRECT per intfloat/multilingual-e5-base model card
    prefix = "passage: " if role == "passage" else "query: "
    return f"{prefix}{cleaned}"


class EmbeddingService:
    """
    Thread-safe lazy loader for the three embedding models.
    Models are loaded once per process and kept in memory to avoid repeated disk/Hub I/O.
    Configures bounded CPU threads, runs under `torch.inference_mode()`, and caches
    recent query embeddings (exact float32 vectors) to eliminate redundant CPU spikes.
    """

    def __init__(self) -> None:
        self._models: Dict[EmbeddingModelKey, object] = {}
        self._lock = threading.Lock()
        self._threads_configured = False
        self._query_cache: "OrderedDict[Tuple[EmbeddingModelKey, E5Mode, str], Tuple[float, ...]]" = (
            OrderedDict()
        )
        self._cache_lock = threading.Lock()

    def _configure_cpu_threads(self) -> None:
        if self._threads_configured:
            return
        if settings.EMBEDDING_DEVICE == "cpu" and settings.EMBEDDING_NUM_THREADS > 0:
            import torch

            torch.set_num_threads(settings.EMBEDDING_NUM_THREADS)
        self._threads_configured = True

    def clear_query_cache(self) -> None:
        with self._cache_lock:
            self._query_cache.clear()

    def get_model(self, model_key: EmbeddingModelKey):
        if model_key in self._models:
            return self._models[model_key]

        with self._lock:
            if model_key in self._models:
                return self._models[model_key]

            self._configure_cpu_threads()
            from sentence_transformers import SentenceTransformer

            spec = MODEL_SPECS[model_key]
            kwargs = {"device": settings.EMBEDDING_DEVICE}
            if settings.HF_TOKEN:
                kwargs["token"] = settings.HF_TOKEN

            model = SentenceTransformer(spec.repo_id, **kwargs)
            self._models[model_key] = model
            return model

    def embed_passages(
        self,
        texts: Sequence[str],
        model_key: EmbeddingModelKey,
        e5_mode: E5Mode = E5Mode.CORRECT,
    ) -> List[List[float]]:
        if not texts:
            return []
        formatted = [
            format_text_for_model(t, model_key=model_key, role="passage", e5_mode=e5_mode)
            for t in texts
        ]
        model = self.get_model(model_key)
        vectors = self._encode_inference(model, formatted, batch_size=settings.EMBEDDING_BATCH_SIZE)
        return [vec.tolist() for vec in vectors]

    def embed_query(
        self,
        query: str,
        model_key: EmbeddingModelKey,
        e5_mode: E5Mode = E5Mode.CORRECT,
    ) -> List[float]:
        formatted = format_text_for_model(query, model_key=model_key, role="query", e5_mode=e5_mode)
        cache_key = (model_key, e5_mode, formatted)
        max_entries = settings.EMBEDDING_QUERY_CACHE_SIZE

        if max_entries > 0:
            with self._cache_lock:
                cached = self._query_cache.get(cache_key)
                if cached is not None:
                    self._query_cache.move_to_end(cache_key)
                    return list(cached)

        model = self.get_model(model_key)
        vector = self._encode_inference(model, [formatted], batch_size=1)[0]
        result = vector.tolist()

        if max_entries > 0:
            with self._cache_lock:
                self._query_cache[cache_key] = tuple(result)
                self._query_cache.move_to_end(cache_key)
                while len(self._query_cache) > max_entries:
                    self._query_cache.popitem(last=False)

        return result

    @staticmethod
    def _encode_inference(model, texts: Sequence[str], batch_size: int):
        try:
            import torch
        except ImportError:
            return model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )

        with torch.inference_mode():
            return model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )

    def embed_passages_all_models(
        self,
        texts: Sequence[str],
    ) -> Dict[EmbeddingModelKey, List[List[float]]]:
        """Embed a document's chunks with all three production models."""
        return {
            EmbeddingModelKey.U2T02: self.embed_passages(texts, EmbeddingModelKey.U2T02),
            EmbeddingModelKey.SYMMETRIC: self.embed_passages(texts, EmbeddingModelKey.SYMMETRIC),
            EmbeddingModelKey.E5: self.embed_passages(
                texts, EmbeddingModelKey.E5, e5_mode=E5Mode.CORRECT
            ),
        }


embedding_service = EmbeddingService()
