"""Print the chat ID of everyone who has privately messaged the bot.

Run it before the service starts. It never prints the token.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def read_token():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    env_file = Path("~/.openjarvis/telegram.env").expanduser()
    if not token and env_file.exists():
        for line in env_file.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "TELEGRAM_BOT_TOKEN":
                token = value.strip().strip("\"'")
    return token


def private_chats(updates):
    """Map chat ID to sender's first name, private chats only."""
    chats = {}
    for update in updates:
        chat = update.get("message", {}).get("chat", {})
        if chat.get("type") == "private":
            chats[chat["id"]] = chat.get("first_name", "")
    return chats


def main():
    token = read_token()
    if not token:
        print("No token found in ~/.openjarvis/telegram.env", file=sys.stderr)
        return 1
    # Errors are reported without the URL, which contains the token.
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/getUpdates", timeout=10
        ) as response:
            updates = json.load(response)["result"]
    except urllib.error.HTTPError as e:
        print(f"Telegram refused the request (HTTP {e.code})", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Request failed ({type(e).__name__})", file=sys.stderr)
        return 1
    chats = private_chats(updates)
    if not chats:
        print("No messages yet. Send your bot a message, then run this again.")
        return 1
    for chat_id, name in chats.items():
        print(f"{chat_id}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
