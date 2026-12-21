"""Tests for persisted chat generation metadata."""

from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI


def test_generation_metadata_derives_throughput_when_backend_rate_is_missing():
    result = SimpleNamespace(
        total_duration_seconds=None,
        completion_tokens=63,
        reasoning_tokens=54,
        generation_tokens_per_second=None,
    )
    request = SimpleNamespace(started_at=10.0, finished_at=14.67)

    metadata = BetterVRAMdAPI._generation_metadata(result, request=request)

    assert metadata["elapsed_seconds"] == pytest.approx(4.67)
    assert metadata["completion_tokens"] == 63
    assert metadata["reasoning_tokens"] == 54
    assert metadata["tokens_per_second"] == pytest.approx(63 / 4.67)


def test_generation_metadata_prefers_backend_measured_throughput():
    result = SimpleNamespace(
        total_duration_seconds=4.0,
        completion_tokens=63,
        reasoning_tokens=54,
        generation_tokens_per_second=22.5,
    )

    metadata = BetterVRAMdAPI._generation_metadata(result)

    assert metadata["tokens_per_second"] == 22.5
