from __future__ import annotations

import sys

import pytest

from vramd.plugins.integration_process import (
    IntegrationProcessError,
    spawn_bubblewrap_integration,
)


def test_integration_process_owns_separate_stdio_and_captures_stderr():
    source = (
        "import sys; "
        "sys.stderr.write('diagnostic line' + chr(10)); sys.stderr.flush(); "
        "line = sys.stdin.readline(); "
        "sys.stdout.write(line); sys.stdout.flush()"
    )
    child = spawn_bubblewrap_integration((sys.executable, "-c", source))
    try:
        child.stdin.write(b"mcp-stdio-message" + bytes([10]))
        child.stdin.flush()
        assert child.stdout.readline() == b"mcp-stdio-message" + bytes([10])
        assert child.wait() == 0
        assert child.diagnostics() == "diagnostic line"
    finally:
        if child.poll() is None:
            child.terminate()
        child.close()


def test_integration_process_reports_early_exit_and_closes_pipes():
    child = spawn_bubblewrap_integration((sys.executable, "-c", "raise SystemExit(7)"))
    assert child.wait() == 7
    assert child.poll() == 7
    child.close()
    assert child.stderr_stream is None


def test_integration_process_terminate_reaps_a_running_child():
    child = spawn_bubblewrap_integration((sys.executable, "-c", "import time; time.sleep(60)"))
    try:
        assert child.terminate() < 0
    finally:
        child.close()


def test_integration_process_kills_and_reaps_child_that_ignores_sigterm():
    source = (
        "import signal, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); "
        "time.sleep(60)"
    )
    child = spawn_bubblewrap_integration((sys.executable, "-c", source))
    try:
        assert child.stdout.readline() == b"ready\n"
        assert child.terminate(timeout=0.1) < 0
    finally:
        if child.poll() is None:
            child.terminate(timeout=0.1)
        child.close()


@pytest.mark.parametrize(
    "command",
    [
        (),
        "not-an-argv",
        ("relative-executable",),
        (sys.executable, "bad" + chr(0) + "argument"),
    ],
)
def test_integration_process_rejects_invalid_command(command):
    with pytest.raises((IntegrationProcessError, TypeError)):
        spawn_bubblewrap_integration(command)
