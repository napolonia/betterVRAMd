"""Regression tests for per-turn durable image context selection."""

from vramd.api.image_context import filter_message_image_context, resolve_image_context


def _user(client_id, text, *image_ids):
    content = [{"type": "text", "text": text}]
    content.extend(
        {"type": "image_attachment", "attachment_id": image_id}
        for image_id in image_ids
    )
    return {"role": "user", "client_message_id": client_id, "content": content}


def test_repeated_image_question_reactivates_latest_image():
    messages = [
        _user("image-1", "Describe this image", "a" * 32),
        {"role": "assistant", "content": "It shows a red car."},
        _user("followup", "What else can you tell me about it?"),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == {"a" * 32}


def test_followup_about_assistant_answer_is_text_only():
    messages = [
        _user("image-1", "Describe this image", "a" * 32),
        {"role": "assistant", "content": "It shows a red car."},
        _user("followup", "I want to discuss the subject of your answer, not the image."),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == set()


def test_new_image_replaces_older_active_image():
    messages = [
        _user("image-1", "Describe this image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Now describe this picture", "b" * 32),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="image-2"
    ) == {"b" * 32}


def test_explicit_older_image_reference_selects_requested_image():
    messages = [
        _user("image-1", "First image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Second image", "b" * 32),
        {"role": "assistant", "content": "A blue bicycle."},
        _user("followup", "Compare the first image again."),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == {"a" * 32}


def test_explicit_multiple_image_reference_selects_all_images():
    messages = [
        _user("image-1", "First image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Second image", "b" * 32),
        {"role": "assistant", "content": "A blue bicycle."},
        _user("followup", "Compare both images."),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == {"a" * 32, "b" * 32}


def test_unrelated_text_followup_does_not_replay_historical_images():
    messages = [
        _user("image-1", "Describe this image", "a" * 32),
        {"role": "assistant", "content": "It shows a red car."},
        _user("followup", "What is the capital of Portugal?"),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == set()


def test_unselected_images_are_removed_without_losing_text_or_library_parts():
    content = [
        {"type": "text", "text": "Compare the latest image."},
        {"type": "image_attachment", "attachment_id": "a" * 32},
        {"type": "library_document", "library_file_id": "b" * 32},
        {"type": "image_attachment", "attachment_id": "c" * 32},
    ]

    assert filter_message_image_context(content, {"c" * 32}) == [
        content[0], content[2], content[3]
    ]



def test_explicit_image_context_override_selects_only_requested_prior_images():
    messages = [
        _user("image-1", "First image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Second image", "b" * 32),
        {"role": "assistant", "content": "A blue bicycle."},
        _user("followup", "Let's return to the visual details."),
    ]

    assert resolve_image_context(
        messages,
        current_client_message_id="followup",
        image_context_attachment_ids={"a" * 32},
    ) == {"a" * 32}



def test_second_one_selects_second_image():
    messages = [
        _user("image-1", "First image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Second image", "b" * 32),
        {"role": "assistant", "content": "A blue bicycle."},
        _user("followup", "Tell me more about the second one."),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == {"b" * 32}


def test_both_of_them_selects_all_prior_images():
    messages = [
        _user("image-1", "First image", "a" * 32),
        {"role": "assistant", "content": "A red car."},
        _user("image-2", "Second image", "b" * 32),
        {"role": "assistant", "content": "A blue bicycle."},
        _user("followup", "Compare both of them."),
    ]

    assert resolve_image_context(
        messages, current_client_message_id="followup"
    ) == {"a" * 32, "b" * 32}
