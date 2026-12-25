"""Refuse to start the Telegram bot unless it is locked to one private chat.

OpenJarvis answers everyone when allowed_chat_ids is empty, so this runs
before `jarvis serve` and fails on any unsafe setting.
"""

import importlib.util
import os
import re
import sys
import tomllib
from pathlib import Path


def config_path(env):
    """The config file OpenJarvis will load, following its own overrides."""
    if env.get("OPENJARVIS_CONFIG"):
        return Path(env["OPENJARVIS_CONFIG"]).expanduser()
    home = env.get("OPENJARVIS_HOME") or "~/.openjarvis"
    return Path(home).expanduser() / "config.toml"


def check(config, env):
    """Return a list of problems. An empty list means it is safe to start."""
    channel = config.get("channel", {})
    telegram = channel.get("telegram", {})
    errors = []
    if channel.get("enabled") is not True:
        errors.append("[channel] enabled must be true")
    if channel.get("default_channel") != "telegram":
        errors.append('[channel] default_channel must be "telegram"')
    if channel.get("default_agent") != "simple":
        errors.append('[channel] default_agent must be "simple" (no tools from chat)')
    chat_id = telegram.get("allowed_chat_ids")
    # A string holding one positive number: groups have negative IDs.
    if not isinstance(chat_id, str) or not re.fullmatch(r"[1-9][0-9]*", chat_id):
        errors.append("[channel.telegram] allowed_chat_ids must be one private chat ID, in quotes")
    if telegram.get("bot_token"):
        errors.append("remove bot_token from config.toml; it belongs in telegram.env")
    if not env.get("TELEGRAM_BOT_TOKEN"):
        errors.append("TELEGRAM_BOT_TOKEN is not set")
    if config.get("server", {}).get("host", "127.0.0.1") != "127.0.0.1":
        errors.append('[server] host must be "127.0.0.1"')
    return errors


def missing_packages():
    # Without "telegram" OpenJarvis silently drops to send-only mode.
    return [m for m in ("telegram", "fastapi", "uvicorn") if not importlib.util.find_spec(m)]


def main():
    path = config_path(os.environ)
    try:
        with path.open("rb") as f:
            config = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"Not starting: cannot read {path}: {e}", file=sys.stderr)
        return 1
    errors = check(config, os.environ)
    errors += [f"Python package missing: {m}" for m in missing_packages()]
    for error in errors:
        print(f"Not starting: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
