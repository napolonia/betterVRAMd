"""Unit tests for current VRAMDManager model lifecycle delegation.

These tests use mocks only; they do not start a worker or load a model.
"""

from threading import RLock
from unittest.mock import Mock

import pytest

from vramd.core.manager import VRAMdManager


@pytest.fixture
def manager():
    """Create a manager shell without initializing hardware components."""
    instance = VRAMdManager.__new__(VRAMdManager)
    instance._operation_lock = RLock()
    instance.lifecycle = Mock()
    return instance


def test_register_model_delegates_to_lifecycle(manager):
    registered = object()
    manager.lifecycle.register_model.return_value = registered

    result = manager.register_model("/models/example.gguf")

    manager.lifecycle.register_model.assert_called_once_with(
        "/models/example.gguf"
    )
    assert result is registered


def test_unregister_model_delegates_to_lifecycle(manager):
    manager.unregister_model("example")

    manager.lifecycle.unregister_model.assert_called_once_with("example")
