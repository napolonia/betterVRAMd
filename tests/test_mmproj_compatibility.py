"""Conservative metadata-only multimodal projector compatibility checks."""

from vramd.models.mmproj import assess_projector_compatibility


def test_qwen3vl_matching_dimensions_are_compatible_but_unverified():
    result = assess_projector_compatibility(
        {
            "architecture": "qwen35",
            "metadata": {"qwen35.embedding_length": 2560},
        },
        {
            "metadata": {
                "general.type": "mmproj",
                "clip.projector_type": "qwen3vl_merger",
                "clip.vision.projection_dim": 2560,
            },
        },
    )

    assert result.status == "structurally_compatible_unverified"
    assert any("cannot prove exact fine-tune" in item for item in result.reasons)


def test_qwen3vl_dimension_mismatch_is_definite():
    result = assess_projector_compatibility(
        {
            "architecture": "qwen35",
            "metadata": {"qwen35.embedding_length": 2560},
        },
        {
            "metadata": {
                "general.type": "mmproj",
                "clip.projector_type": "qwen3vl_merger",
                "clip.vision.projection_dim": 2048,
            },
        },
    )

    assert result.status == "definite_mismatch"


def test_non_projector_gguf_is_definite_mismatch():
    result = assess_projector_compatibility(
        {"architecture": "qwen35", "metadata": {}},
        {"metadata": {"general.type": "model"}},
    )

    assert result.status == "definite_mismatch"


def test_unknown_projector_metadata_remains_unverified():
    result = assess_projector_compatibility(
        {"architecture": "unknown", "metadata": {}},
        {"metadata": {"general.type": "mmproj"}},
    )

    assert result.status == "unverified"


def test_qwen3vl_projector_rejects_unrelated_model_architecture():
    result = assess_projector_compatibility(
        {
            "architecture": "llama",
            "metadata": {"llama.embedding_length": 2560},
        },
        {
            "metadata": {
                "general.type": "mmproj",
                "clip.projector_type": "qwen3vl_merger",
                "clip.vision.projection_dim": 2560,
            },
        },
    )

    assert result.status == "definite_mismatch"
