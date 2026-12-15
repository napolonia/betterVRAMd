from __future__ import annotations

import os
from pathlib import Path

import pytest

from vramd.plugins import cgroup_v2
from vramd.plugins.cgroup_v2 import (
    CgroupV2Error,
    CgroupV2ResourceScope,
    build_cgroup_exec_wrapper,
)
from vramd.plugins.sandbox_policy import SandboxResourceLimits


def _delegated_root(tmp_path: Path) -> tuple[Path, Path]:
    mount = tmp_path / "cgroup2"
    root = mount / "delegated"
    root.mkdir(parents=True)
    (root / "cgroup.controllers").write_text("cpu memory pids\n", encoding="ascii")
    (root / "cgroup.subtree_control").write_text("memory pids\n", encoding="ascii")
    (root / "cgroup.type").write_text("domain\n", encoding="ascii")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"29 23 0:26 / {mount} rw,nosuid,nodev,noexec,relatime - cgroup2 cgroup rw\n",
        encoding="utf-8",
    )
    return root, mountinfo


def test_cgroup_exec_wrapper_places_helper_before_exec_and_is_valid_python():
    command = ("/usr/bin/bwrap", "--unshare-net", "--", "/usr/bin/python3")
    wrapper = build_cgroup_exec_wrapper(
        command,
        python_executable="/usr/bin/python3",
        cgroup_procs_fd=17,
    )

    assert wrapper[:3] == ("/usr/bin/python3", "-I", "-c")
    assert wrapper[4:6] == ("17", "--")
    assert wrapper[6:] == command
    compile(wrapper[3], "<cgroup-placement-helper>", "exec")
    assert "os.write(fd, payload)" in wrapper[3]
    assert "os.execv(argv[0], argv)" in wrapper[3]


@pytest.mark.parametrize(
    "command,interpreter,fd",
    [
        ((), "/usr/bin/python3", 9),
        (("/bin/true",), "python3", 9),
        (("/bin/true",), "/usr/bin/python3", 2),
        (("/bin/true", "\x00bad"), "/usr/bin/python3", 9),
    ],
)
def test_cgroup_exec_wrapper_rejects_invalid_inputs(command, interpreter, fd):
    with pytest.raises(CgroupV2Error):
        build_cgroup_exec_wrapper(
            command,
            python_executable=interpreter,
            cgroup_procs_fd=fd,
        )


def test_cgroup_mount_detection_decodes_mountinfo_escapes(tmp_path):
    mount = tmp_path / "mount with space"
    mount.mkdir()
    target = mount / "delegated"
    target.mkdir()
    mountinfo = tmp_path / "mountinfo"
    escaped = str(mount).replace(" ", "\\040")
    mountinfo.write_text(
        f"29 23 0:26 / {escaped} rw - cgroup2 cgroup rw\n",
        encoding="utf-8",
    )

    assert cgroup_v2._find_cgroup2_mount(target, mountinfo) == mount


def test_resource_scope_applies_limits_and_cleans_empty_leaf(tmp_path, monkeypatch):
    root, mountinfo = _delegated_root(tmp_path)
    original_mkdir = Path.mkdir

    def mkdir_with_fake_cgroup_controls(path, *args, **kwargs):
        result = original_mkdir(path, *args, **kwargs)
        if path.parent == root and path.name.startswith("bettervramd-"):
            for name in ("memory.max", "pids.max", "cgroup.procs", "cgroup.kill"):
                (path / name).write_text("", encoding="ascii")
        return result

    monkeypatch.setattr(Path, "mkdir", mkdir_with_fake_cgroup_controls)
    scope = CgroupV2ResourceScope.create(
        root,
        "sample.plugin",
        SandboxResourceLimits(memory_bytes=268435456, process_count=12),
        mountinfo_path=mountinfo,
    )

    assert (scope.path / "memory.max").read_text(encoding="ascii").strip() == "268435456"
    assert (scope.path / "pids.max").read_text(encoding="ascii").strip() == "12"
    assert scope.procs_fd >= 3
    scope.close_placement_fd()
    original_rmdir = Path.rmdir

    def rmdir_as_cgroupfs(directory):
        if directory == scope.path:
            for name in ("memory.max", "pids.max", "cgroup.procs", "cgroup.kill"):
                control = directory / name
                if control.exists():
                    control.unlink()
        return original_rmdir(directory)

    monkeypatch.setattr(Path, "rmdir", rmdir_as_cgroupfs)
    scope.cleanup_after_exit()
    assert not scope.path.exists()


def test_resource_scope_requires_delegated_controllers(tmp_path):
    root, mountinfo = _delegated_root(tmp_path)
    (root / "cgroup.subtree_control").write_text("memory\n", encoding="ascii")

    with pytest.raises(CgroupV2Error, match="required controllers"):
        CgroupV2ResourceScope.create(
            root,
            "sample.plugin",
            SandboxResourceLimits(process_count=4),
            mountinfo_path=mountinfo,
        )


def test_resource_scope_rejects_cgroup_mount_root(tmp_path):
    root, mountinfo = _delegated_root(tmp_path)
    mount = root.parent
    (root / "cgroup.controllers").write_text("memory pids\n", encoding="ascii")
    with pytest.raises(CgroupV2Error, match="filesystem root"):
        CgroupV2ResourceScope.create(
            mount,
            "sample.plugin",
            SandboxResourceLimits(memory_bytes=1024),
            mountinfo_path=mountinfo,
        )


def test_resource_scope_rejects_symlinked_delegation(tmp_path):
    root, mountinfo = _delegated_root(tmp_path)
    linked = tmp_path / "linked"
    linked.symlink_to(root, target_is_directory=True)

    with pytest.raises(CgroupV2Error, match="symbolic links"):
        CgroupV2ResourceScope.create(
            linked,
            "sample.plugin",
            SandboxResourceLimits(memory_bytes=1024),
            mountinfo_path=mountinfo,
        )


def test_resource_scope_refuses_cleanup_while_processes_remain(tmp_path):
    leaf = tmp_path / "leaf"
    leaf.mkdir()
    (leaf / "cgroup.procs").write_text("1234\n", encoding="ascii")
    (leaf / "cgroup.kill").write_text("", encoding="ascii")
    fd = os.open(leaf / "cgroup.procs", os.O_WRONLY)
    scope = CgroupV2ResourceScope(path=leaf, _procs_fd=fd)

    with pytest.raises(CgroupV2Error, match="processes remain"):
        scope.cleanup()


def test_resource_scope_kill_all_uses_kernel_subtree_control(tmp_path):
    leaf = tmp_path / "leaf"
    leaf.mkdir()
    (leaf / "cgroup.procs").write_text("1234\\n", encoding="ascii")
    (leaf / "cgroup.kill").write_text("", encoding="ascii")
    scope = CgroupV2ResourceScope(path=leaf, _procs_fd=-1)

    scope.kill_all()

    assert (leaf / "cgroup.kill").read_text(encoding="ascii") == "1"
