# notify-ntfy

Push notifications via [ntfy.sh](https://ntfy.sh) when Claude Code is waiting
for your input.

## What it does

When Claude finishes work and needs your input, a notification is sent to your
phone after a configurable delay (default: 60 seconds). If you respond before
the timer expires, the notification is cancelled.

Notifications include the hostname, project name, and what Claude is waiting
for (e.g., "Waiting for: Edit").

## Installation

Copy the `notify-ntfy/` folder to your Claude Code skills directory:

```bash
cp -r notify-ntfy/ ~/.claude/skills/notify-ntfy/
```

Then run `/ntfy setup` in Claude Code to configure hooks and subscribe on your
phone.

## Requirements

- Python 3.8+ on PATH (as `python`)
- Network access to ntfy.sh (or your own ntfy server)
- ntfy app on your phone ([Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy) / [iOS](https://apps.apple.com/app/ntfy/id1625396347))

## Commands

| Command | Description |
|---------|-------------|
| `/ntfy setup` | First-time setup wizard |
| `/ntfy test` | Send a test notification |
| `/ntfy config [key] [value]` | View or change settings |
| `/ntfy status` | Show current config and hook status |
| `/ntfy enable` | Enable notifications |
| `/ntfy disable` | Pause notifications |

## Configuration

Config is stored at `~/.claude/skills/notify-ntfy/ntfy-config.json`:

| Key | Default | Description |
|-----|---------|-------------|
| `topic` | `<user>_claude_<host>` | ntfy topic name |
| `timer_seconds` | `60` | Seconds to wait before sending |
| `server` | `https://ntfy.sh` | ntfy server URL |
| `enabled` | `true` | Toggle notifications |

## How it works

Five Claude Code hooks power the notifications, all calling `ntfy-hook.py`:

1. **Notification hook** (async) — when a permission prompt appears, starts a
   timer; if still pending when it expires, sends a push via ntfy.sh
2. **PreToolUse hook** — records the tool name so the push can say
   "Waiting for: Bash" (the tool name isn't in the Notification payload)
3. **PostToolUse hook** — cancels the pending timer once you approve a tool
4. **Stop hook** — cancels on turn end (covers denials and cleanup)
5. **UserPromptSubmit hook** — cancels for idle-prompt notifications

Answering a permission prompt does **not** fire `UserPromptSubmit` (that only
fires when you submit a new text message), which is why cancellation is wired to
`PostToolUse`/`Stop` instead. Pending timers are keyed by `session_id` so
concurrent sessions don't cancel each other.
