"""Per-turn selection of durable conversation images for inference.

This module deliberately uses only message text and attachment references. It
never opens image files or invokes the vision projector.
"""
from __future__ import annotations

import re
from typing import Any


_IMAGE_REFERENCE_RE = re.compile(
    r"\b(?:images?|pictures?|photos?|photographs?|screenshots?|diagrams?|illustrations?|"
    r"attached images?|uploaded images?)\b",
    re.IGNORECASE,
)
_DEICTIC_REFERENCE_RE = re.compile(
    r"\b(?:it|this|that|these|those|the same one|shown|depicted|visible)\b",
    re.IGNORECASE,
)
_ANSWER_FOLLOWUP_RE = re.compile(
    r"\b(?:your answer|the answer|your response|the response|"
    r"what you said|what you wrote|your explanation|the explanation|"
    r"the subject of (?:your|the) answer|the topic of (?:your|the) answer|"
    r"the point you made|the idea you mentioned|the concept you described|"
    r"the claim you made|your reasoning|that explanation|that point|that idea|"
    r"tell me more about (?:the|your) (?:answer|response|explanation|topic|subject|point|idea))\b",
    re.IGNORECASE,
)
_PLURAL_IMAGE_REFERENCE_RE = re.compile(
    r"\b(?:both|all|every|each|these|those|multiple|two|images|pictures|photos|photographs|screenshots)\b", re.IGNORECASE
)
_ORDINAL_IMAGE_REFERENCE_RE = re.compile(
    r"\b(first|1st|second|2nd|third|3rd|fourth|4th|last|previous)\s+"
    r"(?:one|images?|pictures?|photos?|photographs?|screenshots?)\b",
    re.IGNORECASE,
)


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return " ".join(
        part.get("text", "")
        for part in content
        if isinstance(part, dict)
        and part.get("type") == "text"
        and isinstance(part.get("text"), str)
    )


def _image_ids(content: Any) -> list[str]:
    if not isinstance(content, list):
        return []
    return [
        part["attachment_id"]
        for part in content
        if isinstance(part, dict)
        and part.get("type") == "image_attachment"
        and isinstance(part.get("attachment_id"), str)
    ]


def resolve_image_context(
    messages: list[dict[str, Any]],
    *,
    current_client_message_id: str,
    image_context_attachment_ids: set[str] | None = None,
) -> set[str]:
    """Choose durable images relevant to the current user turn.

    New images always win. Otherwise an explicit image reference (or a
    deictic follow-up that is not about the assistant's answer) reactivates
    the most recent image turn. Plural and ordinal references narrow or
    widen that selection. With no clear image reference, historical images
    remain stored but are not sent to inference.
    """
    user_messages = [
        message for message in messages
        if message.get("role") == "user"
    ]
    current = next(
        (
            message for message in reversed(user_messages)
            if message.get("client_message_id") == current_client_message_id
        ),
        None,
    )
    if current is None:
        return set()

    current_ids = _image_ids(current.get("content"))
    if image_context_attachment_ids is not None:
        return set(image_context_attachment_ids) | set(current_ids)
    if current_ids:
        return set(current_ids)

    prompt = _text_from_content(current.get("content"))
    if _ANSWER_FOLLOWUP_RE.search(prompt):
        return set()

    image_turns = [
        (message, _image_ids(message.get("content")))
        for message in user_messages
    ]
    image_turns = [(message, ids) for message, ids in image_turns if ids]
    if not image_turns:
        return set()

    has_image_reference = bool(_IMAGE_REFERENCE_RE.search(prompt))
    has_deictic_reference = bool(_DEICTIC_REFERENCE_RE.search(prompt))
    ordinal = _ORDINAL_IMAGE_REFERENCE_RE.search(prompt)
    plural_reference = bool(_PLURAL_IMAGE_REFERENCE_RE.search(prompt)) and bool(
        re.search(
            r"\\b(?:both|all|these|those|two|multiple)\\s+(?:of\\s+)?(?:them|ones)\\b",
            prompt,
            re.IGNORECASE,
        )
    )
    if not (
        has_image_reference
        or has_deictic_reference
        or ordinal
        or plural_reference
    ):
        return set()

    all_ids = [attachment_id for _, ids in image_turns for attachment_id in ids]
    if ordinal:
        word = ordinal.group(1).lower()
        if word in {"first", "1st"}:
            return {all_ids[0]} if all_ids else set()
        if word in {"second", "2nd"}:
            return {all_ids[1]} if len(all_ids) > 1 else set()
        if word in {"third", "3rd"}:
            return {all_ids[2]} if len(all_ids) > 2 else set()
        if word in {"fourth", "4th"}:
            return {all_ids[3]} if len(all_ids) > 3 else set()
        if word in {"last", "previous"}:
            return {all_ids[-1]} if all_ids else set()

    if _PLURAL_IMAGE_REFERENCE_RE.search(prompt) and (
        has_image_reference
        or re.search(
            r"\b(?:both|all|these|those|two|multiple)\s+(?:of\s+)?(?:them|ones)\b",
            prompt,
            re.IGNORECASE,
        )
    ):
        return set(all_ids)

    # A singular reference, including "what else can you tell me about it?",
    # points to the most recent image turn unless the prompt is answer-focused.
    return set(image_turns[-1][1])


def filter_message_image_context(content: Any, selected_image_ids: set[str]) -> Any:
    """Remove unselected image references without changing text or Library parts."""
    if not isinstance(content, list):
        return content
    filtered = [
        part for part in content
        if not (
            isinstance(part, dict)
            and part.get("type") == "image_attachment"
            and part.get("attachment_id") not in selected_image_ids
        )
    ]
    if not filtered:
        return None
    return filtered
