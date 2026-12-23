"""Versioned source manifests for authoritative conversation context."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any


SOURCE_SCHEMA_VERSION = 1
SOURCE_SELECTION_RULES_VERSION = "conversation_turn_selection_v1"
MESSAGE_FINGERPRINT_VERSION = 1
DEPENDENCY_REVISION_VERSION = 1
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


class ContextSourceError(ValueError):
    """Raised when canonical conversation source metadata cannot be represented."""


def _canonical_json_bytes(value: Any) -> bytes:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return encoded.encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ContextSourceError(
            "Conversation source contains a value that cannot be canonically serialized."
        ) from exc


def _message_fingerprint(message: dict[str, Any]) -> str:
    payload = {
        "fingerprint_version": MESSAGE_FINGERPRINT_VERSION,
        "role": message.get("role"),
        "content": message.get("content"),
        "tool_protocol": message.get("tool_protocol"),
    }
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _assistant_turn_outcome(content: Any) -> str | None:
    if isinstance(content, dict):
        status = content.get("status")
        if isinstance(status, str) and status:
            return status
        if isinstance(content.get("text"), str) and content["text"].strip():
            return "completed"
        if isinstance(content.get("partial_text"), str) and content["partial_text"].strip():
            return "partial"
        return None
    if isinstance(content, str) and content.strip():
        return "completed"
    return None


def _validate_dependency(dependency: Any) -> dict[str, Any]:
    if not isinstance(dependency, dict):
        raise ContextSourceError("Conversation source dependency must be an object.")
    kind = dependency.get("kind")
    source_id = dependency.get("source_id")
    digest = dependency.get("sha256")
    size_bytes = dependency.get("size_bytes")
    mime_type = dependency.get("mime_type")
    if not isinstance(kind, str) or kind not in {"image_attachment", "library_document"}:
        raise ContextSourceError("Conversation source dependency has an unsupported kind.")
    if (
        not isinstance(source_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", source_id)
    ):
        raise ContextSourceError("Conversation source dependency is missing its source ID.")
    if (
        not isinstance(digest, str)
        or not _SHA256_RE.fullmatch(digest)
        or isinstance(size_bytes, bool)
        or not isinstance(size_bytes, int)
        or size_bytes < 1
        or not isinstance(mime_type, str)
    ):
        raise ContextSourceError("Conversation source dependency revision metadata is invalid.")
    allowed_mime_types = (
        {"image/jpeg", "image/png", "image/webp"}
        if kind == "image_attachment"
        else {"text/plain", "text/markdown", "application/pdf"}
    )
    if mime_type not in allowed_mime_types:
        raise ContextSourceError("Conversation source dependency MIME type is unsupported.")
    expected_fields = {
        "kind", "source_id", "sha256", "size_bytes", "mime_type"
    }
    if kind == "library_document":
        expected_fields.update({
            "materialized_text_sha256", "materialized_text_size_bytes"
        })
        if mime_type == "application/pdf":
            expected_fields.add("extraction_method")
    if set(dependency) != expected_fields:
        raise ContextSourceError("Conversation source dependency has an invalid shape.")

    result = {
        "kind": kind,
        "source_id": source_id,
        "sha256": digest,
        "size_bytes": size_bytes,
        "mime_type": mime_type,
    }
    if kind == "library_document":
        materialized_digest = dependency.get("materialized_text_sha256")
        materialized_size = dependency.get("materialized_text_size_bytes")
        if (
            not isinstance(materialized_digest, str)
            or not _SHA256_RE.fullmatch(materialized_digest)
            or isinstance(materialized_size, bool)
            or not isinstance(materialized_size, int)
            or materialized_size < 0
        ):
            raise ContextSourceError("Library document materialized-text revision is invalid.")
        result["materialized_text_sha256"] = materialized_digest
        result["materialized_text_size_bytes"] = materialized_size
        extraction_method = dependency.get("extraction_method")
        if mime_type == "application/pdf":
            if not isinstance(extraction_method, str) or not extraction_method:
                raise ContextSourceError("PDF dependency is missing its extraction method.")
            result["extraction_method"] = extraction_method
        elif extraction_method is not None:
            raise ContextSourceError("Only PDF dependencies may declare a text extraction method.")
    elif any(
        field in dependency
        for field in (
            "materialized_text_sha256",
            "materialized_text_size_bytes",
            "extraction_method",
        )
    ):
        raise ContextSourceError("Image attachment dependency contains document-only metadata.")
    return result


CANONICAL_HISTORY_SOURCE_SCHEMA_VERSION = 1
CANONICAL_HISTORY_SOURCE_KIND = "canonical_history_snapshot_v1"


def build_canonical_history_source_manifest(
    source_messages: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    *,
    conversation_id: str,
    timeline_generation: int,
) -> dict[str, Any]:
    """Describe every persisted canonical message without inference eligibility rules.

    Positions must be ordered, but gaps, role sequences, incomplete turns and
    non-completed assistant outcomes are valid source history.
    """
    if not isinstance(conversation_id, str) or not conversation_id:
        raise ContextSourceError("Canonical history source requires a conversation ID.")
    if (
        isinstance(timeline_generation, bool)
        or not isinstance(timeline_generation, int)
        or timeline_generation < 0
    ):
        raise ContextSourceError("Canonical history timeline generation is invalid.")
    if not isinstance(source_messages, list):
        raise ContextSourceError("Canonical history source messages must be a list.")

    entries: list[dict[str, Any]] = []
    seen_message_ids: set[str] = set()
    previous_position = -1
    for message in source_messages:
        if not isinstance(message, dict):
            raise ContextSourceError("Canonical history source row must be an object.")
        message_id = message.get("id")
        position = message.get("position")
        role = message.get("role")
        client_message_id = message.get("client_message_id")
        if not isinstance(message_id, str) or not message_id:
            raise ContextSourceError("Canonical history row is missing its database ID.")
        if message_id in seen_message_ids:
            raise ContextSourceError("Canonical history contains duplicate database IDs.")
        if (
            isinstance(position, bool)
            or not isinstance(position, int)
            or position < 0
            or position <= previous_position
        ):
            raise ContextSourceError("Canonical history positions must be strictly increasing.")
        if role not in {"system", "developer", "user", "assistant"}:
            raise ContextSourceError("Canonical history contains an unsupported persisted role.")
        if client_message_id is not None and not isinstance(client_message_id, str):
            raise ContextSourceError("Canonical client message provenance is invalid.")

        entry = {
            "message_id": message_id,
            "position": position,
            "role": role,
            "fingerprint": _message_fingerprint(message),
        }
        if client_message_id is not None:
            entry["client_message_id"] = client_message_id
        if role == "assistant":
            entry["turn_outcome"] = _assistant_turn_outcome(message.get("content"))
        entries.append(entry)
        seen_message_ids.add(message_id)
        previous_position = position

    if not isinstance(dependencies, list):
        raise ContextSourceError("Canonical history dependencies must be a list.")
    normalized_dependencies: list[dict[str, Any]] = []
    seen_dependencies: dict[tuple[str, str], dict[str, Any]] = {}
    for dependency in dependencies:
        normalized = _validate_dependency(dependency)
        key = (normalized["kind"], normalized["source_id"])
        existing = seen_dependencies.get(key)
        if existing is not None:
            if existing != normalized:
                raise ContextSourceError(
                    "A canonical history dependency has conflicting content revisions."
                )
            continue
        seen_dependencies[key] = normalized
        normalized_dependencies.append(normalized)

    return {
        "schema_version": CANONICAL_HISTORY_SOURCE_SCHEMA_VERSION,
        "source_kind": CANONICAL_HISTORY_SOURCE_KIND,
        "message_fingerprint_version": MESSAGE_FINGERPRINT_VERSION,
        "dependency_revision_version": DEPENDENCY_REVISION_VERSION,
        "conversation_id": conversation_id,
        "timeline_generation": timeline_generation,
        "messages": entries,
        "dependencies": normalized_dependencies,
    }


def build_context_source_snapshot(
    source_messages: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    *,
    current_client_message_id: str,
) -> dict[str, Any]:
    """Build the immutable canonical source description for one inference turn.

    Inputs are unmodified DB message rows and dependencies collected while
    resolving only the attachment/document parts that actually enter inference.
    Transient Tool protocol and request-level instructions are intentionally
    not accepted here.
    """
    if not isinstance(source_messages, list) or not source_messages:
        raise ContextSourceError("Persistent conversation source must contain messages.")
    if (
        not isinstance(current_client_message_id, str)
        or not current_client_message_id
    ):
        raise ContextSourceError("Current conversation message identity is missing.")

    entries: list[dict[str, Any]] = []
    seen_message_ids: set[str] = set()
    previous_position = -1
    current_matches = 0
    for message in source_messages:
        if not isinstance(message, dict):
            raise ContextSourceError("Canonical conversation source row must be an object.")
        message_id = message.get("id")
        position = message.get("position")
        role = message.get("role")
        client_message_id = message.get("client_message_id")
        if not isinstance(message_id, str) or not message_id:
            raise ContextSourceError("Canonical conversation source row is missing its database ID.")
        if message_id in seen_message_ids:
            raise ContextSourceError("Canonical conversation source contains duplicate database IDs.")
        if (
            isinstance(position, bool)
            or not isinstance(position, int)
            or position < 0
            or position <= previous_position
        ):
            raise ContextSourceError("Canonical conversation source positions must be strictly increasing.")
        if role not in {"user", "assistant"}:
            raise ContextSourceError("Canonical conversation source contains an unsupported role.")
        if client_message_id is not None and not isinstance(client_message_id, str):
            raise ContextSourceError("Canonical client message provenance is invalid.")
        is_current = role == "user" and client_message_id == current_client_message_id
        if is_current:
            current_matches += 1
        entry = {
            "message_id": message_id,
            "position": position,
            "role": role,
            "selection_kind": (
                "current_user" if is_current else "eligible_historical_turn_member"
            ),
            "fingerprint": _message_fingerprint(message),
        }
        if client_message_id is not None:
            entry["client_message_id"] = client_message_id
        if role == "assistant":
            entry["turn_outcome"] = _assistant_turn_outcome(message.get("content"))
        entries.append(entry)
        seen_message_ids.add(message_id)
        previous_position = position

    if current_matches != 1:
        raise ContextSourceError("Canonical source must contain the current user message exactly once.")

    if not isinstance(dependencies, list):
        raise ContextSourceError("Conversation source dependencies must be a list.")
    normalized_dependencies: list[dict[str, Any]] = []
    seen_dependencies: dict[tuple[str, str], dict[str, Any]] = {}
    for dependency in dependencies:
        normalized = _validate_dependency(dependency)
        key = (normalized["kind"], normalized["source_id"])
        existing = seen_dependencies.get(key)
        if existing is not None:
            if existing != normalized:
                raise ContextSourceError(
                    "A conversation source dependency has conflicting content revisions."
                )
            continue
        seen_dependencies[key] = normalized
        normalized_dependencies.append(normalized)

    return {
        "schema_version": SOURCE_SCHEMA_VERSION,
        "selection_rules_version": SOURCE_SELECTION_RULES_VERSION,
        "message_fingerprint_version": MESSAGE_FINGERPRINT_VERSION,
        "dependency_revision_version": DEPENDENCY_REVISION_VERSION,
        "messages": entries,
        "dependencies": normalized_dependencies,
    }
