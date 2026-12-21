"""Exercise Windows pipe startup and shutdown without a network or open port."""

import os
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows input pipe regression")
def test_idle_web_session_exits_with_stdin_still_open():
    # Simulate Textual Serve. The parent keeps the pipe open until its child
    # has fully exited. Sending a key or closing stdin would hide the bug.
    script = """
import sys
from munshi.app import Terminal

def finish(self):
    assert 'openbb_core.app.version' in sys.modules
    self.set_timer(0.25, self.exit)

Terminal.on_mount = finish
Terminal.on_resize = lambda self, event: None
Terminal().run()
"""
    env = {**os.environ, "TEXTUAL_DRIVER": "textual.drivers.web_driver:WebDriver"}
    with subprocess.Popen(
        [sys.executable, "-c", script],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    ) as child:
        try:
            assert child.wait(timeout=30) == 0
        finally:
            if child.poll() is None:
                child.kill()
