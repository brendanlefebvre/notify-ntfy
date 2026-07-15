#!/usr/bin/env python3
"""Tests for ntfy-hook.py.

Run: python3 test_hook.py
Exercises the notification/cancel logic without network or real sleeps.
"""

import importlib.util
import os
import tempfile

# Load the dash-named module by path.
_spec = importlib.util.spec_from_file_location(
    "ntfy_hook", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ntfy-hook.py")
)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

# Namespace by PID so concurrent test processes don't share temp files.
SESSION = f"test-session-{os.getpid()}-primary"
OTHER = f"test-session-{os.getpid()}-other"

_sent = []
_failures = []


def _reset():
    _sent.clear()
    for key in (SESSION, OTHER):
        hook.remove_marker(key)
        try:
            os.remove(hook.state_path("lasttool", key))
        except FileNotFoundError:
            pass


def _install_stubs(timer=0, sleep_hook=None):
    hook.ensure_config = lambda: {
        "enabled": True,
        "timer_seconds": timer,
        "server": "https://ntfy.sh",
        "topic": "test_topic",
    }
    hook.send_notification = lambda cfg, title, body: _sent.append((title, body)) or True
    hook.time.sleep = (lambda s: None) if sleep_hook is None else sleep_hook


def _set_context(payload):
    hook.read_hook_context = lambda: payload


def check(name, cond):
    status = "ok  " if cond else "FAIL"
    if not cond:
        _failures.append(name)
    print(f"  [{status}] {name}")


def test_filter_ignores_non_permission():
    _reset()
    _install_stubs()
    _set_context({"notification_type": "idle_prompt", "session_id": SESSION,
                  "cwd": "/x/proj"})
    hook.cmd_notify()
    check("idle_prompt does not send", _sent == [])
    check("idle_prompt writes no marker", hook.read_marker(SESSION) is None)


def test_permission_prompt_sends_with_tool_label():
    _reset()
    _install_stubs()
    # PreToolUse stashes the tool name.
    _set_context({"tool_name": "Bash", "session_id": SESSION})
    hook.cmd_record_tool()
    check("record-tool stashes Bash", hook.read_lasttool(SESSION) == "Bash")
    # Notification fires, not cancelled -> should send with the tool label.
    _set_context({"notification_type": "permission_prompt", "session_id": SESSION,
                  "cwd": "/home/me/notify-ntfy"})
    hook.cmd_notify()
    check("permission_prompt sends once", len(_sent) == 1)
    check("body carries tool name", _sent and _sent[0][1] == "Waiting for: Bash")
    check("title carries project", _sent and _sent[0][0].endswith(":: notify-ntfy]"))


def test_answered_during_wait_does_not_send():
    """Regression: the reported bug. User answers the prompt while notify is
    waiting -> cancel fires (PostToolUse) -> nothing should be sent."""
    _reset()

    def answer_during_sleep(_seconds):
        # Simulate the PostToolUse cancel hook firing mid-wait.
        _set_context({"hook_event_name": "PostToolUse", "session_id": SESSION,
                      "tool_name": "Bash"})
        hook.cmd_cancel()

    _install_stubs(timer=1, sleep_hook=answer_during_sleep)
    _set_context({"notification_type": "permission_prompt", "session_id": SESSION,
                  "cwd": "/home/me/proj"})
    hook.cmd_notify()
    check("cancelled prompt sends nothing", _sent == [])
    check("marker cleaned up after cancel", hook.read_marker(SESSION) is None)


def test_cancel_is_session_scoped():
    _reset()
    hook.write_marker(SESSION)
    _install_stubs()
    _set_context({"session_id": OTHER})
    hook.cmd_cancel()
    check("cancel for other session leaves marker", hook.read_marker(SESSION) is not None)
    _set_context({"session_id": SESSION})
    hook.cmd_cancel()
    check("cancel for same session removes marker", hook.read_marker(SESSION) is None)
    _reset()


def test_superseded_prompt_not_double_sent():
    """A newer prompt overwrites the marker during the wait; the older notify
    must see the pid no longer matches and bow out (no double-send)."""
    _reset()
    import json

    def newer_prompt_takes_over(_seconds):
        # A second notify (different pid) overwrites the marker mid-wait.
        with open(hook.state_path("pending", SESSION), "w") as f:
            json.dump({"pid": os.getpid() + 999999, "timestamp": 0}, f)

    _install_stubs(timer=1, sleep_hook=newer_prompt_takes_over)
    _set_context({"notification_type": "permission_prompt", "session_id": SESSION,
                  "cwd": "/x"})
    hook.cmd_notify()
    check("superseded notify sends nothing", _sent == [])
    _reset()


if __name__ == "__main__":
    tempfile.gettempdir()  # touch, ensures importable state
    print("test_filter_ignores_non_permission")
    test_filter_ignores_non_permission()
    print("test_permission_prompt_sends_with_tool_label")
    test_permission_prompt_sends_with_tool_label()
    print("test_answered_during_wait_does_not_send")
    test_answered_during_wait_does_not_send()
    print("test_cancel_is_session_scoped")
    test_cancel_is_session_scoped()
    print("test_superseded_prompt_not_double_sent")
    test_superseded_prompt_not_double_sent()
    print()
    if _failures:
        print(f"FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
        raise SystemExit(1)
    print("All checks passed.")
