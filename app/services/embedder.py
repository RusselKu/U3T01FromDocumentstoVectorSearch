import enum
import threading
from dataclasses import dataclass
from typing import Dict, List, Literal, Sequence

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
    """

    def __init__(self) -> None:
        self._models: Dict[EmbeddingModelKey, object] = {}
        self._lock = threading.Lock()

    def get_model(self, model_key: EmbeddingModelKey):
        if model_key in self._models:
            return self._models[model_key]

        with self._lock:
            if model_key in self._models:
                return self._models[model_key]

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
        vectors = model.encode(
            formatted,
            batch_size=settings.EMBEDDING_BATCH_SIZE,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [vec.tolist() for vec in vectors]

    def embed_query(
        self,
        query: str,
        model_key: EmbeddingModelKey,
        e5_mode: E5Mode = E5Mode.CORRECT,
    ) -> List[float]:
        formatted = format_text_for_model(query, model_key=model_key, role="query", e5_mode=e5_mode)
        model = self.get_model(model_key)
        vector = model.encode(
            [formatted],
            batch_size=1,
            normalize_embeddings=True,
            show_progress_bar=False,
        )[0]
        return vector.tolist()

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
