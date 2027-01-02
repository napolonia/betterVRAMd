from types import SimpleNamespace

import pytest

from vramd.cli import toolbox


def test_uninstall_checks_package_exists_before_confirmation(monkeypatch):
    calls = []

    class PackageService:
        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(("cleanup_ready", plugin_id))

    class ReadOnlyService:
        def plugin(self, plugin_id):
            calls.append(("lookup", plugin_id))
            return None

    monkeypatch.setattr(
        toolbox, "_recover_manage_package_state", lambda: PackageService()
    )
    monkeypatch.setattr(toolbox, "_service", lambda: ReadOnlyService())
    monkeypatch.setattr(
        toolbox,
        "_confirm_package_operation",
        lambda *args, **kwargs: pytest.fail("must not prompt for an unknown package"),
    )

    args = SimpleNamespace(
        plugin_id="asdad",
        delete_data=False,
        yes=False,
    )

    with pytest.raises(ValueError, match="Toolbox package 'asdad' was not found"):
        toolbox.handle_manage_uninstall(args)

    assert calls == [("lookup", "asdad")]
