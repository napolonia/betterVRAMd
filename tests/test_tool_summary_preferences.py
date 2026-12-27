from __future__ import annotations

import pytest

from vramd.plugins.tool_summary_preferences import ToolSummaryPreferenceStore


def test_summary_preference_has_no_override_by_default(tmp_path):
    store = ToolSummaryPreferenceStore(tmp_path / "tool-summary.sqlite3")
    assert store.get_override("sample.plugin", "sample.tool") is None


def test_summary_preference_override_is_per_tool_and_persists(tmp_path):
    path = tmp_path / "tool-summary.sqlite3"
    first = ToolSummaryPreferenceStore(path)
    first.set_override("sample.plugin", "first.tool", True)
    first.set_override("sample.plugin", "second.tool", False)

    second = ToolSummaryPreferenceStore(path)
    assert second.get_override("sample.plugin", "first.tool") is True
    assert second.get_override("sample.plugin", "second.tool") is False
    assert second.get_override("other.plugin", "first.tool") is None


def test_summary_preference_can_be_cleared_to_restore_manifest_default(tmp_path):
    store = ToolSummaryPreferenceStore(tmp_path / "tool-summary.sqlite3")
    store.set_override("sample.plugin", "sample.tool", True)
    assert store.set_override("sample.plugin", "sample.tool", None) is None
    assert store.get_override("sample.plugin", "sample.tool") is None


@pytest.mark.parametrize(
    ("plugin_id", "component_id"),
    [("", "sample.tool"), ("../outside", "sample.tool"), ("sample.plugin", "../outside")],
)
def test_summary_preference_rejects_invalid_identity(tmp_path, plugin_id, component_id):
    store = ToolSummaryPreferenceStore(tmp_path / "tool-summary.sqlite3")
    with pytest.raises(ValueError):
        store.get_override(plugin_id, component_id)


@pytest.mark.parametrize("value", [1, 0, "true", [], {}])
def test_summary_preference_override_requires_boolean_or_null(tmp_path, value):
    store = ToolSummaryPreferenceStore(tmp_path / "tool-summary.sqlite3")
    with pytest.raises(ValueError, match="summary_enabled"):
        store.set_override("sample.plugin", "sample.tool", value)
