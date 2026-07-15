#!/usr/bin/env python3
"""ntfy-hook.py — Claude Code notification hook for ntfy.sh.

Wiring (see SKILL.md):
  PreToolUse      -> record-tool  (stash the tool name for labeling)
  Notification    -> notify       (async; fires only for permission prompts)
  PostToolUse     -> cancel       (approved tool ran -> user responded)
  Stop            -> cancel       (turn ended -> covers denials / cleanup)
  UserPromptSubmit-> cancel       (covers idle-prompt notifications)

State files live in the temp dir, keyed by session_id so cancel reliably
targets the right pending notification even across concurrent sessions.
"""

import getpass
import json
import os
import platform
import sys
import time
import tempfile
import urllib.request
import urllib.error

CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.environ.get("NTFY_CONFIG") or os.path.join(CONFIG_DIR, "ntfy-config.json")


def default_config():
    return {
        "topic": f"{getpass.getuser()}_claude_{platform.node().split('.')[0]}",
        "timer_seconds": 60,
        "server": "https://ntfy.sh",
        "enabled": True,
    }


def load_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_config(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
        f.write("\n")


def ensure_config():
    config = load_config()
    if config is None:
        config = default_config()
        save_config(config)
    return config


def read_hook_context():
    try:
        if sys.stdin.isatty():
            return None
        raw = sys.stdin.read()
        if not raw.strip():
            return None
        return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        return None


def session_key(context):
    """Stable per-session key. All hooks in a session share the same
    session_id, so state written by one hook is found by another. Falls back
    to the parent PID if session_id is somehow absent."""
    if context and context.get("session_id"):
        return str(context["session_id"])
    return f"ppid-{os.getppid()}"


def state_path(kind, key):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
    return os.path.join(tempfile.gettempdir(), f"claude-ntfy-{safe}.{kind}")


# --- pending-notification marker ------------------------------------------

def write_marker(key):
    path = state_path("pending", key)
    data = {"pid": os.getpid(), "timestamp": time.time()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


def read_marker(key):
    try:
        with open(state_path("pending", key), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def remove_marker(key):
    try:
        os.remove(state_path("pending", key))
    except FileNotFoundError:
        pass


def cleanup_stale(max_age_seconds):
    tmpdir = tempfile.gettempdir()
    now = time.time()
    for name in os.listdir(tmpdir):
        if not name.startswith("claude-ntfy-"):
            continue
        full = os.path.join(tmpdir, name)
        try:
            if now - os.path.getmtime(full) > max_age_seconds:
                os.remove(full)
        except OSError:
            pass


# --- tool-name stash (written by PreToolUse, read by notify) ---------------

def write_lasttool(key, tool):
    try:
        with open(state_path("lasttool", key), "w", encoding="utf-8") as f:
            f.write(str(tool))
    except OSError:
        pass


def read_lasttool(key):
    try:
        with open(state_path("lasttool", key), encoding="utf-8") as f:
            return f.read().strip() or None
    except (FileNotFoundError, OSError):
        return None


def extract_tool_name(context):
    if context is None:
        return None
    for k in ("tool_name", "toolName", "tool"):
        val = context.get(k)
        if val:
            return str(val)
    return None


# --- notification sending --------------------------------------------------

def build_message(context, tool_name):
    hostname = platform.node().split(".")[0]
    cwd = (context or {}).get("cwd") or os.getcwd()
    project = os.path.basename(cwd.rstrip("/")) or cwd
    title = f"Claude Code [{hostname} :: {project}]"
    body = f"Waiting for: {tool_name}" if tool_name else "Claude is waiting for your response"
    return title, body


def send_notification(config, title, body):
    url = f"{config['server'].rstrip('/')}/{config['topic']}"
    data = body.encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "text/plain")
    req.add_header("Title", title)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status in (200, 201, 202)
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as e:
        print(f"ntfy error: {e}", file=sys.stderr)
        return False


# --- commands --------------------------------------------------------------

def cmd_record_tool():
    context = read_hook_context()
    tool = extract_tool_name(context)
    if tool:
        write_lasttool(session_key(context), tool)


def cmd_notify():
    config = ensure_config()
    if not config.get("enabled", True):
        return

    context = read_hook_context()
    # Only notify when Claude is blocked on a tool permission prompt.
    if not context or context.get("notification_type") != "permission_prompt":
        return

    key = session_key(context)
    tool_name = read_lasttool(key)

    timer = config.get("timer_seconds", 60)
    if isinstance(timer, bool) or not isinstance(timer, (int, float)) or timer < 0:
        print(f"ntfy: invalid timer_seconds ({timer!r}); using 60", file=sys.stderr)
        timer = 60
    cleanup_stale(timer * 2)
    write_marker(key)

    # The approval-path cancel is PostToolUse, which fires only after the tool
    # finishes. A tool that runs longer than `timer` can therefore still yield
    # one spurious notification. PreToolUse can't help — it fires *before* the
    # permission prompt (we use it for record-tool). Rare with typical timers.
    time.sleep(timer)

    marker = read_marker(key)
    if marker is None or marker.get("pid") != os.getpid():
        return  # cancelled, or superseded by a newer prompt

    remove_marker(key)
    title, body = build_message(context, tool_name)
    send_notification(config, title, body)


def cmd_cancel():
    context = read_hook_context()
    if context and context.get("session_id"):
        remove_marker(session_key(context))
    else:
        # No session id in payload — best effort by parent PID.
        remove_marker(f"ppid-{os.getppid()}")


def cmd_test():
    config = ensure_config()
    title, _ = build_message(None, None)
    body = "Test notification — ntfy is working!"
    ok = send_notification(config, title, body)
    if ok:
        print("OK: test notification sent")
    else:
        print("FAIL: could not send notification", file=sys.stderr)
    sys.exit(0 if ok else 1)


def main():
    if len(sys.argv) < 2:
        print("Usage: ntfy-hook.py <notify|cancel|record-tool|test>", file=sys.stderr)
        sys.exit(1)

    command = sys.argv[1]
    if command == "notify":
        cmd_notify()
    elif command == "cancel":
        cmd_cancel()
    elif command == "record-tool":
        cmd_record_tool()
    elif command == "test":
        cmd_test()
    else:
        print(f"Unknown command: {command}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
