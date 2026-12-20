from __future__ import annotations

import json

import pytest

from vramd.plugins.python_lockfile import (
    MAX_PYTHON_LOCKFILE_BYTES,
    PYPI_INDEX_URL,
    PythonLockfileError,
    validate_python_lockfile,
)


def valid_lockfile(**overrides):
    artifact = {
        "kind": "python-wheel",
        "name": "example_library",
        "version": "2.4.1",
        "filename": "example_library-2.4.1-py3-none-any.whl",
        "sha256": "a" * 64,
        "requires_python": ">=3.14",
        "tags": ["py3-none-any"],
    }
    payload = {
        "lock_version": 1,
        "source": PYPI_INDEX_URL,
        "artifacts": [artifact],
    }
    payload.update(overrides)
    return payload


def lock_error(payload, code):
    with pytest.raises(PythonLockfileError) as caught:
        validate_python_lockfile(payload)
    assert caught.value.code == code
    return caught.value


def test_valid_lockfile_normalizes_artifact_identity_and_order():
    result = validate_python_lockfile(json.dumps(valid_lockfile()).encode())

    assert result.lock_version == 1
    assert result.source == "https://pypi.org"
    assert len(result.artifacts) == 1
    artifact = result.artifacts[0]
    assert artifact.name == "example-library"
    assert artifact.version == "2.4.1"
    assert artifact.filename == "example_library-2.4.1-py3-none-any.whl"
    assert artifact.sha256 == "a" * 64
    assert artifact.requires_python == ">=3.14"
    assert artifact.tags == ("py3-none-any",)


def test_empty_wheel_closure_is_valid():
    result = validate_python_lockfile(valid_lockfile(artifacts=[]))
    assert result.artifacts == ()


@pytest.mark.parametrize("version", [True, 0, 2, "1"])
def test_lock_version_must_be_exact_supported_integer(version):
    lock_error(valid_lockfile(lock_version=version), "lockfile_version_unsupported")


@pytest.mark.parametrize("source", [
    "https://pypi.org/simple",
    "https://pypi.org.evil.example",
    "http://pypi.org",
    "https://files.pythonhosted.org",
    None,
])
def test_only_canonical_pypi_index_is_supported(source):
    lock_error(valid_lockfile(source=source), "lockfile_source_unsupported")


def test_unknown_top_level_and_artifact_fields_are_rejected():
    payload = valid_lockfile(extra=True)
    lock_error(payload, "lockfile_schema_invalid")

    artifact = dict(payload["artifacts"][0], url="https://example.invalid/file.whl")
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_schema")


def test_artifact_kind_and_name_are_validated():
    artifact = dict(valid_lockfile()["artifacts"][0], kind="sdist")
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_kind")

    artifact = dict(valid_lockfile()["artifacts"][0], name="../example")
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_name")


@pytest.mark.parametrize("version", ["2.4.0", "2.4.1+local"])
def test_wheel_filename_must_match_exact_name_and_version(version):
    artifact = dict(
        valid_lockfile()["artifacts"][0],
        version=version,
    )
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_identity")


@pytest.mark.parametrize("filename", [
    "../example_library-2.4.1-py3-none-any.whl",
    "example_library-2.4.1-cp313-cp313-manylinux_2_17_x86_64.whl",
    "example_library-2.4.1.zip",
])
def test_filename_must_be_safe_wheel_and_compatible(filename):
    lock_error(
        valid_lockfile(artifacts=[dict(valid_lockfile()["artifacts"][0], filename=filename)]),
        "lockfile_artifact_filename",
    )


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64, None])
def test_sha256_must_be_lowercase_64_character_hex(digest):
    lock_error(
        valid_lockfile(artifacts=[dict(valid_lockfile()["artifacts"][0], sha256=digest)]),
        "lockfile_artifact_sha256",
    )


@pytest.mark.parametrize("requires_python", [
    ">=3.15",
    "=>3.14",
    ">=3.14 || <4",
    "===3.14",
    "~=3.15.1",
])
def test_requires_python_must_be_supported_and_include_cpython_314(requires_python):
    lock_error(
        valid_lockfile(artifacts=[dict(
            valid_lockfile()["artifacts"][0],
            requires_python=requires_python,
        )]),
        "lockfile_python_incompatible",
    )


@pytest.mark.parametrize("requires_python", [
    None,
    ">=3.14",
    ">=3.10,<4",
    ">= 3.10",
    ">= 3.10, < 4",
    ">=3.14, <4",
    "==3.14.*",
    "!=3.13.*",
    "~=3.14",
    ">=3.14.1",
    "~=3.14.1",
])
def test_requires_python_accepts_supported_constraints(requires_python):
    result = validate_python_lockfile(valid_lockfile(artifacts=[dict(
        valid_lockfile()["artifacts"][0],
        requires_python=requires_python,
    )]))
    assert result.artifacts[0].requires_python == requires_python


def test_tags_must_exactly_match_filename_and_be_unique():
    artifact = dict(valid_lockfile()["artifacts"][0], tags=["cp314-cp314-manylinux_2_17_x86_64"])
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_tags")

    artifact = dict(valid_lockfile()["artifacts"][0], tags=["py3-none-any", "py3-none-any"])
    lock_error(valid_lockfile(artifacts=[artifact]), "lockfile_artifact_tags")


def test_duplicate_distribution_version_is_rejected_even_with_name_aliases():
    first = valid_lockfile()["artifacts"][0]
    second = dict(first, name="example-library")
    lock_error(valid_lockfile(artifacts=[first, second]), "lockfile_artifact_duplicate")


def test_duplicate_json_keys_are_rejected():
    payload = (
        b'{"lock_version":1,"source":"https://pypi.org",'
        b'"source":"https://pypi.org","artifacts":[]}'
    )
    lock_error(payload, "lockfile_invalid_json")


@pytest.mark.parametrize("payload", [
    b'{"lock_version":1,"source":"https://pypi.org","artifacts":[],"x":NaN}',
    b'{"lock_version":1,"source":"https://pypi.org","artifacts":',
    b'\xff',
])
def test_invalid_json_and_non_finite_values_are_rejected(payload):
    lock_error(payload, "lockfile_invalid_json")


def test_lockfile_size_is_bounded_before_json_parsing():
    payload = b" " * (MAX_PYTHON_LOCKFILE_BYTES + 1)
    lock_error(payload, "lockfile_too_large")


def test_lockfile_nesting_is_bounded():
    nested = 0
    for _ in range(20):
        nested = [nested]
    lock_error(
        {"lock_version": 1, "source": PYPI_INDEX_URL, "artifacts": [], "nested": nested},
        "lockfile_too_deep",
    )


def test_lockfile_artifact_count_is_bounded():
    artifact = valid_lockfile()["artifacts"][0]
    lock_error(
        valid_lockfile(artifacts=[dict(artifact, version=f"2.4.{index}", filename=f"example_library-2.4.{index}-py3-none-any.whl") for index in range(257)]),
        "lockfile_artifact_count",
    )



def test_mapping_input_rejects_non_finite_numbers():
    lock_error(
        {
            "lock_version": 1,
            "source": PYPI_INDEX_URL,
            "artifacts": [],
            "unexpected": float("nan"),
        },
        "lockfile_invalid_json",
    )


def test_mapping_input_is_subject_to_encoded_size_limit():
    lock_error(
        {
            "lock_version": 1,
            "source": "x" * MAX_PYTHON_LOCKFILE_BYTES,
            "artifacts": [],
        },
        "lockfile_too_large",
    )
