from __future__ import annotations


import pytest

from vramd.plugins import linux_sandbox


def test_capability_report_is_ready_only_when_all_required_primitives_exist():
    report = linux_sandbox.LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path="/usr/bin/bwrap",
        bubblewrap_version="bubblewrap 0.10.0",
        namespace_probe_passed=True,
        landlock_abi=3,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=("memory", "pids"),
    )

    assert report.ready_for_backend is True
    assert report.failure_code is None


@pytest.mark.parametrize(
    "changes",
    [
        {"bubblewrap_path": None},
        {"bubblewrap_version": None},
        {"namespace_probe_passed": False},
        {"landlock_abi": None},
        {"landlock_abi": 0},
        {"seccomp_library": None},
        {"platform": "windows"},
    ],
)
def test_capability_report_is_not_ready_when_a_required_primitive_is_missing(changes):
    values = {
        "platform": "linux",
        "bubblewrap_path": "/usr/bin/bwrap",
        "bubblewrap_version": "bubblewrap 0.10.0",
        "namespace_probe_passed": True,
        "landlock_abi": 3,
        "seccomp_library": "libseccomp.so.2",
        "cgroup2_controllers": (),
    }
    values.update(changes)

    assert linux_sandbox.LinuxSandboxCapabilities(**values).ready_for_backend is False


def test_trusted_executable_rejects_relative_paths():
    with pytest.raises(linux_sandbox.LinuxSandboxProbeError, match="absolute"):
        linux_sandbox._trusted_executable("bwrap")


def test_trusted_executable_rejects_symlink(tmp_path):
    target = tmp_path / "bwrap-real"
    target.write_text("#!/bin/sh\nexit 0\n")
    target.chmod(0o755)
    link = tmp_path / "bwrap"
    link.symlink_to(target)

    with pytest.raises(linux_sandbox.LinuxSandboxProbeError, match="non-symlink"):
        linux_sandbox._trusted_executable(link)


def test_trusted_executable_rejects_group_or_world_writable(tmp_path):
    executable = tmp_path / "bwrap"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o777)

    with pytest.raises(linux_sandbox.LinuxSandboxProbeError, match="writable"):
        linux_sandbox._trusted_executable(executable)


def test_landlock_probe_uses_runtime_syscall_query(monkeypatch):
    calls = []

    class FakeSyscall:
        restype = None

        def __call__(self, *args):
            calls.append(args)
            return 4

    class FakeLibc:
        syscall = FakeSyscall()

    monkeypatch.setattr(linux_sandbox.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(linux_sandbox.ctypes, "CDLL", lambda *args, **kwargs: FakeLibc())

    assert linux_sandbox._probe_landlock_abi() == 4
    assert calls and calls[0][0].value == 444
    assert calls[0][3].value == 1


def test_landlock_probe_returns_unavailable_for_unsupported_arch(monkeypatch):
    monkeypatch.setattr(linux_sandbox.platform, "machine", lambda: "mips")
    assert linux_sandbox._probe_landlock_abi() is None


def test_seccomp_probe_returns_only_loadable_library(monkeypatch):
    monkeypatch.setattr(linux_sandbox.ctypes.util, "find_library", lambda name: "libseccomp.so.2")
    monkeypatch.setattr(linux_sandbox.ctypes, "CDLL", lambda *args, **kwargs: object())
    assert linux_sandbox._probe_seccomp_library() == "libseccomp.so.2"

    def fail(*args, **kwargs):
        raise OSError("missing")

    monkeypatch.setattr(linux_sandbox.ctypes, "CDLL", fail)
    assert linux_sandbox._probe_seccomp_library() is None


def test_cgroup_controller_probe_is_bounded_to_known_controllers(tmp_path):
    path = tmp_path / "cgroup.controllers"
    path.write_text("cpu memory pids unknown\n")

    assert linux_sandbox._read_cgroup2_controllers(path) == ("cpu", "memory", "pids")


def test_probe_rejects_invalid_timeout():
    with pytest.raises(ValueError, match="timeout"):
        linux_sandbox.probe_linux_sandbox(timeout=0)


def test_non_linux_probe_returns_unsupported_without_running_commands(monkeypatch):
    monkeypatch.setattr(linux_sandbox.platform, "system", lambda: "Windows")

    report = linux_sandbox.probe_linux_sandbox()

    assert report.platform == "windows"
    assert report.ready_for_backend is False
    assert report.failure_code == "unsupported_platform"


def test_linux_probe_reports_missing_bubblewrap_without_claiming_ready(monkeypatch):
    monkeypatch.setattr(linux_sandbox.platform, "system", lambda: "Linux")
    monkeypatch.setattr(linux_sandbox.shutil, "which", lambda name: None)
    monkeypatch.setattr(linux_sandbox, "_probe_landlock_abi", lambda: 3)
    monkeypatch.setattr(linux_sandbox, "_probe_seccomp_library", lambda: "libseccomp.so.2")
    monkeypatch.setattr(linux_sandbox, "_read_cgroup2_controllers", lambda: ("memory",))

    report = linux_sandbox.probe_linux_sandbox()

    assert report.failure_code == "bubblewrap_missing"
    assert report.ready_for_backend is False


def test_linux_probe_reports_namespace_failure_and_missing_kernel_controls(monkeypatch, tmp_path):
    executable = tmp_path / "bwrap"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    monkeypatch.setattr(linux_sandbox.platform, "system", lambda: "Linux")
    monkeypatch.setattr(linux_sandbox.shutil, "which", lambda name: str(executable))
    monkeypatch.setattr(linux_sandbox, "_probe_bubblewrap", lambda path, timeout: ("bubblewrap 0.10", False, "unshare failed: Operation not permitted"))
    monkeypatch.setattr(linux_sandbox, "_probe_landlock_abi", lambda: None)
    monkeypatch.setattr(linux_sandbox, "_probe_seccomp_library", lambda: None)
    monkeypatch.setattr(linux_sandbox, "_read_cgroup2_controllers", lambda: ())

    report = linux_sandbox.probe_linux_sandbox()

    assert report.namespace_probe_passed is False
    assert report.namespace_error == "unshare failed: Operation not permitted"
    assert report.failure_code == "required_namespaces_unavailable"
    assert report.ready_for_backend is False


def test_bubblewrap_probe_uses_explicit_required_namespaces_and_never_shell(monkeypatch, tmp_path):
    executable = tmp_path / "bwrap"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    calls = []

    class Result:
        stdout = "bubblewrap 0.10.0"
        stderr = b""
        returncode = 0

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[-1] == "--version":
            return Result()
        return Result()

    monkeypatch.setattr(linux_sandbox.subprocess, "run", fake_run)

    version, passed, diagnostic = linux_sandbox._probe_bubblewrap(executable, timeout=2)

    assert version == "bubblewrap 0.10.0"
    assert passed is True
    assert diagnostic is None
    assert len(calls) == 2
    command, kwargs = calls[1]
    assert "--unshare-user" in command
    assert "--unshare-pid" in command
    assert "--unshare-net" in command
    assert "--disable-userns" in command
    assert command[command.index("--ro-bind") + 1:command.index("--ro-bind") + 3] == ["/usr", "/usr"]
    lib_bind = command.index("--ro-bind", command.index("--ro-bind") + 1)
    assert command[lib_bind + 1:lib_bind + 3] == ["/lib", "/lib"]
    assert "--ro-bind-try" in command
    assert command[command.index("--ro-bind-try") + 1:command.index("--ro-bind-try") + 3] == ["/lib64", "/lib64"]
    assert kwargs.get("shell", False) is False
    assert kwargs["stdin"] is linux_sandbox.subprocess.DEVNULL

 
def test_bubblewrap_probe_returns_diagnostic_when_process_cannot_be_started(monkeypatch, tmp_path):
    executable = tmp_path / "bwrap"
    executable.write_text("#!/bin/sh\\nexit 0\\n")
    executable.chmod(0o755)
    calls = 0

    class VersionResult:
        stdout = "bubblewrap 0.11.1"

    def fake_run(command, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return VersionResult()
        raise OSError("simulated execution failure")

    monkeypatch.setattr(linux_sandbox.subprocess, "run", fake_run)

    version, passed, diagnostic = linux_sandbox._probe_bubblewrap(executable, timeout=2)

    assert version == "bubblewrap 0.11.1"
    assert passed is False
    assert diagnostic == "Bubblewrap namespace probe could not run: OSError."
