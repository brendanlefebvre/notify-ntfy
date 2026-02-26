#!/usr/bin/env python3
"""Send a message to an ntfy.sh topic."""

import argparse
import sys
import urllib.request
import urllib.error


def main():
    parser = argparse.ArgumentParser(
        prog="send-ntfy",
        description="Send a message to an ntfy.sh topic.",
    )
    parser.add_argument("topic", help="The ntfy topic to publish to")
    parser.add_argument("message", help="The message body to send")
    parser.add_argument(
        "--server",
        default="https://ntfy.sh",
        metavar="URL",
        help="ntfy server base URL (default: https://ntfy.sh)",
    )
    parser.add_argument("--title", default=None, help="Optional message title")
    args = parser.parse_args()

    url = f"{args.server.rstrip('/')}/{args.topic}"
    data = args.message.encode()

    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "text/plain")
    if args.title:
        req.add_header("Title", args.title)

    try:
        with urllib.request.urlopen(req) as resp:
            if resp.status not in (200, 201, 202):
                print(f"Error: server returned {resp.status}", file=sys.stderr)
                sys.exit(1)
    except urllib.error.HTTPError as e:
        print(f"HTTP error {e.code}: {e.reason}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"Connection error: {e.reason}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
