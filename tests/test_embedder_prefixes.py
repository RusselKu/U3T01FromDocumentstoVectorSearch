from app.services.embedder import (
    MODEL_SPECS,
    E5Mode,
    EmbeddingModelKey,
    format_text_for_model,
)


def test_model_specs_dimensions_and_columns():
    assert MODEL_SPECS[EmbeddingModelKey.U2T02].dimension == 768
    assert MODEL_SPECS[EmbeddingModelKey.U2T02].repo_id == "RusselKuAguilar/simcse-bert-uncased-unsup"
    assert MODEL_SPECS[EmbeddingModelKey.SYMMETRIC].dimension == 384
    assert MODEL_SPECS[EmbeddingModelKey.E5].dimension == 768
    assert MODEL_SPECS[EmbeddingModelKey.E5].is_asymmetric is True


def test_symmetric_models_never_add_prefix():
    for key in (EmbeddingModelKey.U2T02, EmbeddingModelKey.SYMMETRIC):
        assert format_text_for_model("hello world", key, role="query") == "hello world"
        assert format_text_for_model("hello world", key, role="passage") == "hello world"


def test_e5_correct_prefixes():
    assert (
        format_text_for_model("qué es pgvector", EmbeddingModelKey.E5, role="query")
        == "query: qué es pgvector"
    )
    assert (
        format_text_for_model("pgvector es una extensión", EmbeddingModelKey.E5, role="passage")
        == "passage: pgvector es una extensión"
    )


def test_e5_wrong_configurations_for_benchmark():
    # No prefix mode
    assert (
        format_text_for_model(
            "consulta", EmbeddingModelKey.E5, role="query", e5_mode=E5Mode.NO_PREFIX
        )
        == "consulta"
    )
    assert (
        format_text_for_model(
            "documento", EmbeddingModelKey.E5, role="passage", e5_mode=E5Mode.NO_PREFIX
        )
        == "documento"
    )

    # Swapped prefixes mode
    assert (
        format_text_for_model(
            "consulta", EmbeddingModelKey.E5, role="query", e5_mode=E5Mode.SWAPPED
        )
        == "passage: consulta"
    )
    assert (
        format_text_for_model(
            "documento", EmbeddingModelKey.E5, role="passage", e5_mode=E5Mode.SWAPPED
        )
        == "query: documento"
    )
