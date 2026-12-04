"""Conservative metadata-only checks for GGUF multimodal projectors."""

from dataclasses import dataclass
from typing import Literal


CompatibilityStatus = Literal[
    "definite_mismatch",
    "structurally_compatible_unverified",
    "unverified",
]


@dataclass(frozen=True)
class ProjectorCompatibility:
    """Evidence from GGUF metadata; never a runtime compatibility guarantee."""

    status: CompatibilityStatus
    reasons: tuple[str, ...]


def assess_projector_compatibility(
    model: dict,
    projector: dict,
) -> ProjectorCompatibility:
    """Classify only contradictions we can establish from known metadata.

    A matching dimension is structural evidence, not proof that the projector
    was produced for the exact model/fine-tune. Unknown combinations therefore
    remain explicitly unverified.
    """
    model_metadata = model.get("metadata") or {}
    projector_metadata = projector.get("metadata") or {}
    reasons: list[str] = []

    projector_type = projector_metadata.get("general.type")
    if projector_type is not None and projector_type != "mmproj":
        return ProjectorCompatibility(
            "definite_mismatch",
            (f"GGUF general.type is {projector_type!r}, not 'mmproj'.",),
        )
    if projector_type is None:
        reasons.append(
            "Projector GGUF does not declare general.type=mmproj."
        )

    projector_kind = projector_metadata.get("clip.projector_type")
    if projector_kind == "qwen3vl_merger":
        architecture = model.get("architecture")
        if architecture is not None and architecture not in {"qwen35", "qwen3vl"}:
            return ProjectorCompatibility(
                "definite_mismatch",
                (
                    "Qwen3VL merger projector is not a known match for "
                    f"model architecture {architecture!r}.",
                ),
            )
        model_width = (
            model_metadata.get(f"{architecture}.embedding_length")
            if architecture
            else None
        )
        projector_width = projector_metadata.get(
            "clip.vision.projection_dim"
        )
        if (
            isinstance(model_width, int)
            and not isinstance(model_width, bool)
            and isinstance(projector_width, int)
            and not isinstance(projector_width, bool)
        ):
            if model_width != projector_width:
                return ProjectorCompatibility(
                    "definite_mismatch",
                    (
                        "Qwen3VL projector output dimension "
                        f"({projector_width}) does not match model embedding "
                        f"dimension ({model_width}).",
                    ),
                )
            reasons.append(
                "Qwen3VL projector output dimension matches the model "
                "embedding dimension."
            )
        else:
            reasons.append(
                "Qwen3VL projector/model dimensions are incomplete; "
                "structural compatibility cannot be established."
            )
    else:
        reasons.append(
            "No architecture-specific compatibility rule is available "
            f"for projector type {projector_kind!r}."
        )

    if projector_type == "mmproj" and projector_kind == "qwen3vl_merger":
        if any("matches the model" in reason for reason in reasons):
            return ProjectorCompatibility(
                "structurally_compatible_unverified",
                tuple(reasons + [
                    "Metadata cannot prove exact fine-tune provenance or "
                    "successful runtime image inference."
                ]),
            )

    return ProjectorCompatibility("unverified", tuple(reasons))
